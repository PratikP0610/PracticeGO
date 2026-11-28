import os
import hmac
import secrets
import logging
from pathlib import Path
from app.config import settings

logger = logging.getLogger("practicego.auth")

class AuthService:
    """
    Ephemeral session authentication manager for PracticeGO.
    Generates a cryptographically strong random token on application startup.
    Writes the token to a protected local session file:
    ~/Library/Application Support/PracticeGO/.session_token with strict 0600 permissions.
    Validates client requests using constant-time comparison (hmac.compare_digest).
    Cleans up the session token on shutdown.
    """

    def __init__(self):
        self._active_token: str | None = None
        self.session_file: Path = settings.base_data_dir / ".session_token"

    @property
    def active_token(self) -> str | None:
        return self._active_token

    def initialize(self) -> str:
        """Generates a fresh 256-bit ephemeral token and stores it securely."""
        settings.ensure_directories()
        
        # 32 bytes of secure entropy = 256-bit token
        self._active_token = secrets.token_urlsafe(32)
        
        try:
            # Write with atomic mode 0600
            fd = os.open(
                str(self.session_file),
                os.O_CREAT | os.O_WRONLY | os.O_TRUNC,
                0o600
            )
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(self._active_token)
            
            # Defensive chmod enforcement
            os.chmod(self.session_file, 0o600)
            logger.info("Initialized ephemeral session token in %s (0600 permissions).", self.session_file)
        except Exception as e:
            logger.error("Failed to write session token file: %s", e)
            raise

        return self._active_token

    def rotate(self) -> str:
        """Rotates the active session token and updates the protected session file."""
        logger.info("Rotating application session token...")
        return self.initialize()

    def validate_token(self, token: str | None) -> bool:
        """
        Validates the provided token against the in-memory active session token.
        Uses constant-time comparison to prevent timing attacks.
        """
        if not token or not self._active_token:
            return False
        return hmac.compare_digest(self._active_token, token.strip())

    def cleanup(self) -> None:
        """Removes the session token file on shutdown to prevent stale reuse."""
        try:
            if self.session_file.exists():
                self.session_file.unlink()
                logger.info("Cleaned up session token file on shutdown.")
        except Exception as e:
            logger.warning("Error cleaning up session token file: %s", e)
        finally:
            self._active_token = None

auth_service = AuthService()

async def verify_websocket_auth(token: str | None) -> bool:
    """
    Validates WebSocket connections using the active session token.
    Closes the connection with policy violation (1008) if token is invalid or missing.
    """
    return auth_service.validate_token(token)

