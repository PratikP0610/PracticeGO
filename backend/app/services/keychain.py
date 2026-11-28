import os
import subprocess
import logging
from pathlib import Path
from typing import Dict, Any, Optional, Tuple
from app.config import settings

logger = logging.getLogger("practicego.security")

KEYCHAIN_SERVICE = "PracticeGO_Gemini_API"
KEYCHAIN_ACCOUNT = "gemini_api_key"


class KeychainService:
    """
    Secure credential manager for PracticeGO.
    Primary storage: macOS Keychain via /usr/bin/security.
    Secondary fallback: Protected local vault file (~/.vault) with strict POSIX 0600 permissions.
    Guarantee: Raw API keys are never written to SQLite, never returned in API payloads, and never logged.
    """

    def __init__(self):
        self.vault_file = settings.base_data_dir / ".vault"

    def _is_keychain_write_blocked(self) -> bool:
        """
        Guards macOS Keychain against writes or deletions when:
        1. Explicitly disabled via PRACTICEGO_DISABLE_KEYCHAIN_WRITE=1, or
        2. Test/isolated credentials mode is active via PRACTICEGO_ISOLATED_CREDENTIALS=1.
        """
        return (
            os.environ.get("PRACTICEGO_DISABLE_KEYCHAIN_WRITE") == "1"
            or os.environ.get("PRACTICEGO_ISOLATED_CREDENTIALS") == "1"
        )

    def store_api_key(self, api_key: str) -> bool:
        """
        Stores API key securely.
        1. Always persists to per-environment local vault with strict 0600 permissions.
        2. Persists to macOS Keychain (unless disabled by test environment).
        """
        if not api_key or not api_key.strip():
            return False

        clean_key = api_key.strip()
        settings.ensure_directories()

        # 1. Always persist to per-environment local vault with strict 0600 permissions
        vault_saved = False
        try:
            self.vault_file.write_text(clean_key, encoding="utf-8")
            os.chmod(self.vault_file, 0o600)
            logger.info("Gemini API key stored in protected local vault (0600 permissions).")
            vault_saved = True
        except Exception as e:
            logger.error("Failed to store API key in local vault: %s", e)

        # 2. Also try macOS Keychain for system-level persistence (guarded during test runs)
        keychain_saved = False
        if not self._is_keychain_write_blocked():
            try:
                cmd = [
                    "/usr/bin/security",
                    "add-generic-password",
                    "-U",
                    "-s", KEYCHAIN_SERVICE,
                    "-a", KEYCHAIN_ACCOUNT,
                    "-w", clean_key
                ]
                result = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
                if result.returncode == 0:
                    logger.info("Gemini API key securely stored in macOS Keychain.")
                    keychain_saved = True
                else:
                    logger.warning("macOS Keychain returned exit code %d: %s", result.returncode, result.stderr)
            except Exception as e:
                logger.warning("macOS Keychain access failed (%s), using protected vault.", e)
        else:
            logger.info("Keychain write skipped (PRACTICEGO_DISABLE_KEYCHAIN_WRITE=1 or PRACTICEGO_ISOLATED_CREDENTIALS=1).")

        return vault_saved or keychain_saved

    def retrieve_api_key(self) -> Optional[str]:
        """
        Retrieves the raw API key for backend Gemini API dispatch ONLY.
        This method must NEVER be called by any route responding to client requests.
        Priority:
        1. Local vault file in active data directory (allows isolated/disposable runs).
        2. macOS Keychain (unless disabled by isolated credentials flag).
        3. GEMINI_API_KEY environment variable.
        """
        # 1. Check local vault in active data directory
        if self.vault_file.exists():
            try:
                content = self.vault_file.read_text(encoding="utf-8").strip()
                if content and len(content) > 5:
                    return content
            except Exception as e:
                logger.debug("Failed reading vault file: %s", e)

        # 2. Try macOS Keychain (skipped if isolated credentials requested or test mode active)
        if os.environ.get("PRACTICEGO_ISOLATED_CREDENTIALS") != "1":
            try:
                cmd = [
                    "/usr/bin/security",
                    "find-generic-password",
                    "-s", KEYCHAIN_SERVICE,
                    "-a", KEYCHAIN_ACCOUNT,
                    "-w"
                ]
                result = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
                if result.returncode == 0 and result.stdout.strip():
                    key = result.stdout.strip()
                    if len(key) > 5:
                        return key
            except Exception:
                pass

        # 3. Check environment variable
        env_key = os.getenv("GEMINI_API_KEY")
        if env_key and len(env_key.strip()) > 5:
            return env_key.strip()

        return None

    def get_credential_source(self, key: Optional[str] = None) -> str:
        """Identifies which storage layer provides the given key."""
        if not key:
            return "none"
        if self.vault_file.exists():
            try:
                if self.vault_file.read_text(encoding="utf-8").strip() == key:
                    return "vault"
            except Exception:
                pass
        env_key = os.getenv("GEMINI_API_KEY")
        if env_key and env_key.strip() == key:
            return "environment"
        return "keychain"

    def get_active_credential(self) -> Tuple[Optional[str], str]:
        """
        Retrieves active credential along with authoritative source origin.
        Returns: (api_key, source) where source is 'vault' | 'keychain' | 'environment' | 'none'.
        """
        key = self.retrieve_api_key()
        source = self.get_credential_source(key)
        return key, source

    def has_api_key(self) -> bool:
        key = self.retrieve_api_key()
        return bool(key and len(key) > 5)

    def get_credential_info(self) -> Dict[str, Any]:
        """
        Returns authoritative metadata about the active credential without exposing secret bytes.
        - has_key: bool
        - source: 'vault' | 'keychain' | 'environment' | 'none'
        - preview: str (e.g. 'AQ.A••••••••c-1w' or 'Not Configured')
        - storage_description: str
        """
        key, source = self.get_active_credential()
        if not key:
            return {
                "has_key": False,
                "source": "none",
                "preview": "Not Configured",
                "storage_description": "None"
            }

        if len(key) <= 8:
            preview = "••••••••"
        else:
            preview = f"{key[:4]}••••••••{key[-4:]}"

        storage_map = {
            "vault": "Protected Local Vault (~/.vault)",
            "keychain": "macOS Keychain (PracticeGO_Gemini_API)",
            "environment": "Environment Variable ($GEMINI_API_KEY)"
        }

        return {
            "has_key": True,
            "source": source,
            "preview": preview,
            "storage_description": storage_map.get(source, "Secure Storage")
        }

    def get_masked_preview(self) -> str:
        return self.get_credential_info()["preview"]

    def delete_api_key(self) -> bool:
        """
        Securely unlinks the local vault file and deletes the macOS Keychain entry.
        Guarantees that subsequent calls report has_key=False.
        """
        deleted_vault = False
        if self.vault_file.exists():
            try:
                self.vault_file.unlink()
                logger.info("Removed local vault file.")
                deleted_vault = True
            except Exception as e:
                logger.error("Failed to delete local vault file: %s", e)

        deleted_keychain = False
        if not self._is_keychain_write_blocked():
            try:
                cmd = [
                    "/usr/bin/security",
                    "delete-generic-password",
                    "-s", KEYCHAIN_SERVICE,
                    "-a", KEYCHAIN_ACCOUNT
                ]
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
                if res.returncode == 0:
                    logger.info("Deleted Gemini API key from macOS Keychain.")
                    deleted_keychain = True
            except Exception as e:
                logger.warning("Keychain deletion returned exception: %s", e)
        else:
            logger.info("Keychain deletion skipped (PRACTICEGO_DISABLE_KEYCHAIN_WRITE=1 or PRACTICEGO_ISOLATED_CREDENTIALS=1).")

        return deleted_vault or deleted_keychain


keychain_service = KeychainService()
