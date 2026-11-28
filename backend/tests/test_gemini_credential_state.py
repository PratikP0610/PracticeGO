"""
Isolated Tests for Authoritative Gemini Credential State & Quota Detection.
Tests:
- Test A — No key:
  * Remove/isolate all credentials.
  * Verify application reports GEMINI_API_KEY_MISSING.
  * Verify zero outbound Google requests occur.
- Test B — Valid key:
  * Uses explicitly configured credential.
  * Verifies exact credential source (vault, keychain, environment).
  * Executes small probe, records response status and latency.
- Test C — Quota exhausted:
  * Uses authentic Google HTTP 429 QuotaFailure response.
  * Verifies application reports GEMINI_QUOTA_EXCEEDED.
  * Verifies Google error details (quotaMetric, quotaId, retryDelay, daily_requests) are preserved.
- Security Invariants:
  * Tests cannot mutate real macOS Keychain.
  * Network timeouts are never classified as quota errors.
  * Invalid keys are never classified as quota errors.
"""

import os
import json
import pytest
from unittest.mock import MagicMock, patch
from pathlib import Path

from app.services.keychain import KeychainService, KEYCHAIN_SERVICE, KEYCHAIN_ACCOUNT
from app.services.providers.gemini_provider import GeminiProvider


# =============================================================================
# Test A: No Key Configured (Zero Outbound Requests)
# =============================================================================
def test_a_no_credential_configured_zero_outbound_requests(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """
    Test A — No key:
    - Completely isolates credentials: empty vault file, disabled keychain fallback, unset env var.
    - Verifies provider reports GEMINI_API_KEY_MISSING.
    - Verifies zero outbound network requests to Google.
    - Verifies is_quota_error is strictly False.
    """
    test_keychain = KeychainService()
    test_keychain.vault_file = tmp_path / ".vault"
    if test_keychain.vault_file.exists():
        test_keychain.vault_file.unlink()

    monkeypatch.setenv("PRACTICEGO_ISOLATED_CREDENTIALS", "1")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    provider = GeminiProvider(model="gemini-3.8-flash")

    with patch("app.services.providers.gemini_provider.keychain_service", test_keychain):
        with patch("httpx.Client.post") as mock_http_post:
            result = provider.test_connection()

            # Zero network requests must have occurred
            assert mock_http_post.call_count == 0, "Security violation: Outbound request made when no key configured!"

            assert result["success"] is False
            assert result["code"] == "GEMINI_API_KEY_MISSING"
            assert result["has_key"] is False
            assert result["credential_source"] == "none"
            assert result["is_quota_error"] is False
            assert result["is_auth_error"] is True
            assert "not configured" in result["error_message"].lower()


# =============================================================================
# Test B: Valid Key Handling & Source Tracking
# =============================================================================
def test_b_valid_key_source_tracking_and_successful_response(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """
    Test B — Valid key:
    - Configures credential explicitly in protected local vault.
    - Verifies exact credential source is reported as 'vault'.
    - Dispatches Gemini request and records genuine response status and latency.
    """
    test_keychain = KeychainService()
    test_keychain.vault_file = tmp_path / ".vault"
    test_key = "AIzaSyTestControlledValidProjectKey987654"
    test_keychain.vault_file.write_text(test_key, encoding="utf-8")

    monkeypatch.setenv("PRACTICEGO_ISOLATED_CREDENTIALS", "1")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    provider = GeminiProvider(model="gemini-3.8-flash")

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.text = json.dumps({
        "candidates": [{
            "content": {"parts": [{"text": json.dumps({"status": "ok"})}]},
            "finishReason": "STOP"
        }]
    })

    with patch("app.services.providers.gemini_provider.keychain_service", test_keychain):
        with patch("httpx.Client.post", return_value=mock_resp) as mock_post:
            result = provider.test_connection()

            assert mock_post.call_count == 1
            call_kwargs = mock_post.call_args[1]
            assert call_kwargs["headers"]["x-goog-api-key"] == test_key

            assert result["success"] is True
            assert result["code"] == "GEMINI_AUTHENTICATED"
            assert result["has_key"] is True
            assert result["credential_source"] == "vault"
            assert result["http_status"] == 200
            assert result["is_quota_error"] is False
            assert result["is_auth_error"] is False
            assert result["latency_ms"] >= 0
            assert "Connected to Google Gemini 3.8 Flash" in result["message"]


def test_b_environment_variable_source_tracking(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """
    Test B variant — Verifies source resolution when credential is provided via GEMINI_API_KEY.
    """
    test_keychain = KeychainService()
    test_keychain.vault_file = tmp_path / ".vault"  # Non-existent

    monkeypatch.setenv("PRACTICEGO_ISOLATED_CREDENTIALS", "1")
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaSyEnvVarTestKey1234567890")

    provider = GeminiProvider(model="gemini-3.8-flash")

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.text = json.dumps({"candidates": []})

    with patch("app.services.providers.gemini_provider.keychain_service", test_keychain):
        with patch("httpx.Client.post", return_value=mock_resp):
            result = provider.test_connection()
            assert result["credential_source"] == "environment"
            assert result["has_key"] is True


# =============================================================================
# Test C: Authentic Google Quota Exhaustion Parsing (HTTP 429)
# =============================================================================
def test_c_quota_exhausted_preserves_full_google_metadata(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """
    Test C — Quota exhausted:
    - Injects authentic Google HTTP 429 QuotaFailure response with exact violation structure.
    - Verifies application reports GEMINI_QUOTA_EXCEEDED.
    - Verifies metric, quotaId, limitValue, retryDelay, and daily_requests classification are preserved.
    """
    test_keychain = KeychainService()
    test_keychain.vault_file = tmp_path / ".vault"
    test_keychain.vault_file.write_text("AIzaSyExhaustedProjectKey123456789", encoding="utf-8")

    monkeypatch.setenv("PRACTICEGO_ISOLATED_CREDENTIALS", "1")

    google_429_payload = {
        "error": {
            "code": 429,
            "message": (
                "You exceeded your current quota, please check your plan and billing details. "
                "* Quota exceeded for metric: generativelanguage.googleapis.com/generate_content_free_tier_requests, "
                "limit: 20, model: gemini-3.8-flash, description: Generate content requests per day limit exceeded on Free Tier.\n"
                "Please retry in 18h58m42s."
            ),
            "status": "RESOURCE_EXHAUSTED",
            "details": [
                {
                    "@type": "type.googleapis.com/google.rpc.QuotaFailure",
                    "violations": [
                        {
                            "description": "Generate content requests per day limit exceeded on Free Tier. See https://ai.google.dev/gemini-api/docs/rate-limits.",
                            "quotaMetric": "generativelanguage.googleapis.com/generate_content_free_tier_requests",
                            "quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier",
                            "quotaDimensions": {"model": "gemini-3.8-flash", "location": "global"},
                            "quotaValue": "20"
                        }
                    ]
                },
                {
                    "@type": "type.googleapis.com/google.rpc.RetryInfo",
                    "retryDelay": "68322s"
                }
            ]
        }
    }

    mock_resp = MagicMock()
    mock_resp.status_code = 429
    mock_resp.text = json.dumps(google_429_payload)

    provider = GeminiProvider(model="gemini-3.8-flash")

    with patch("app.services.providers.gemini_provider.keychain_service", test_keychain):
        with patch("httpx.Client.post", return_value=mock_resp):
            result = provider.test_connection()

            assert result["success"] is False
            assert result["code"] == "GEMINI_QUOTA_EXCEEDED"
            assert result["has_key"] is True
            assert result["is_quota_error"] is True
            assert result["is_auth_error"] is False
            assert result["quota_type"] == "daily_requests"
            assert result["retry_delay"] == "68322s"
            assert "Google Free Tier daily request limit reached for gemini-3.8-flash (20 requests/day)" in result["error_message"]
            assert "Resets in 68322s" in result["error_message"]
            assert result["raw_google_error"]["metric"] == "generativelanguage.googleapis.com/generate_content_free_tier_requests"
            assert result["raw_google_error"]["limit"] == "20"


# =============================================================================
# Error Classification Tests: Invalid Key vs Timeout vs Quota
# =============================================================================
def test_invalid_api_key_classified_as_auth_error_not_quota(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """
    Verifies that Google HTTP 400 'API key not valid' is classified as GEMINI_API_KEY_INVALID,
    and is strictly NOT classified as a quota error.
    """
    test_keychain = KeychainService()
    test_keychain.vault_file = tmp_path / ".vault"
    test_keychain.vault_file.write_text("AIzaSyInvalidKeyBadFormat999", encoding="utf-8")

    monkeypatch.setenv("PRACTICEGO_ISOLATED_CREDENTIALS", "1")

    google_400_payload = {
        "error": {
            "code": 400,
            "message": "API key not valid. Please pass a valid API key.",
            "status": "INVALID_ARGUMENT",
            "details": [{"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": "API_KEY_INVALID"}]
        }
    }

    mock_resp = MagicMock()
    mock_resp.status_code = 400
    mock_resp.text = json.dumps(google_400_payload)

    provider = GeminiProvider(model="gemini-3.8-flash")

    with patch("app.services.providers.gemini_provider.keychain_service", test_keychain):
        with patch("httpx.Client.post", return_value=mock_resp):
            result = provider.test_connection()

            assert result["success"] is False
            assert result["code"] == "GEMINI_API_KEY_INVALID"
            assert result["is_quota_error"] is False, "Defect: Invalid API key was classified as quota error!"
            assert result["is_auth_error"] is True
            assert "invalid or unauthorized" in result["error_message"].lower()


def test_network_timeout_never_classified_as_quota_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """
    Verifies that httpx.TimeoutException is classified as NETWORK_UNAVAILABLE,
    and is strictly NOT classified as a quota error.
    """
    import httpx

    test_keychain = KeychainService()
    test_keychain.vault_file = tmp_path / ".vault"
    test_keychain.vault_file.write_text("AIzaSyValidFormatKeyForTimeout123", encoding="utf-8")

    monkeypatch.setenv("PRACTICEGO_ISOLATED_CREDENTIALS", "1")

    provider = GeminiProvider(model="gemini-3.8-flash")

    with patch("app.services.providers.gemini_provider.keychain_service", test_keychain):
        with patch("httpx.Client.post", side_effect=httpx.TimeoutException("Read timeout")):
            result = provider.test_connection()

            assert result["success"] is False
            assert result["code"] == "NETWORK_UNAVAILABLE"
            assert result["is_quota_error"] is False, "Defect: Timeout was classified as quota error!"
            assert result["is_auth_error"] is False
            assert "Network timeout" in result["error_message"]


# =============================================================================
# Security: Key Deletion & Real Keychain Immutability
# =============================================================================
def test_keychain_service_delete_cleans_both_vault_and_keychain(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """
    Verifies delete_api_key unlinks the local vault file and invokes security delete-generic-password
    when keychain write operations are unblocked in the test mock scope.
    """
    monkeypatch.delenv("PRACTICEGO_DISABLE_KEYCHAIN_WRITE", raising=False)
    monkeypatch.delenv("PRACTICEGO_ISOLATED_CREDENTIALS", raising=False)

    test_keychain = KeychainService()
    test_keychain.vault_file = tmp_path / ".vault"
    test_keychain.vault_file.write_text("SecretKeyToDelete12345", encoding="utf-8")

    deleted_cmds = []

    def mock_subprocess_run(cmd, *args, **kwargs):
        deleted_cmds.append(cmd)
        mock = MagicMock()
        mock.returncode = 0
        return mock

    with patch("subprocess.run", side_effect=mock_subprocess_run):
        assert test_keychain.has_api_key() is True
        res = test_keychain.delete_api_key()
        assert res is True
        assert not test_keychain.vault_file.exists()
        assert any("delete-generic-password" in str(c) for c in deleted_cmds)
        assert test_keychain.has_api_key() is False


def test_test_environment_cannot_modify_real_keychain(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """
    Verifies that when PRACTICEGO_DISABLE_KEYCHAIN_WRITE=1,
    storing an API key never calls /usr/bin/security add-generic-password.
    """
    test_keychain = KeychainService()
    test_keychain.vault_file = tmp_path / ".vault"

    monkeypatch.setenv("PRACTICEGO_DISABLE_KEYCHAIN_WRITE", "1")

    with patch("subprocess.run") as mock_subproc:
        test_keychain.store_api_key("DummySecretTestKey999")
        assert mock_subproc.call_count == 0, "Security violation: Test modified real macOS Keychain!"
        assert test_keychain.vault_file.exists()
        assert test_keychain.vault_file.read_text().strip() == "DummySecretTestKey999"


def test_isolated_credentials_blocks_keychain_write_read_and_delete(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """
    Verifies that when PRACTICEGO_ISOLATED_CREDENTIALS=1 alone is set,
    keychain_service.store_api_key, retrieve_api_key, and delete_api_key
    never invoke /usr/bin/security subprocess calls.
    """
    test_keychain = KeychainService()
    test_keychain.vault_file = tmp_path / ".vault"

    monkeypatch.setenv("PRACTICEGO_ISOLATED_CREDENTIALS", "1")
    monkeypatch.delenv("PRACTICEGO_DISABLE_KEYCHAIN_WRITE", raising=False)

    with patch("subprocess.run") as mock_subproc:
        # 1. Store
        test_keychain.store_api_key("IsoSecretKey123")
        assert mock_subproc.call_count == 0, "Security violation: store_api_key invoked subprocess under isolated credentials!"
        assert test_keychain.vault_file.exists()

        # 2. Retrieve (from vault is fine, but if vault removed, keychain lookup should not be called)
        test_keychain.vault_file.unlink()
        retrieved = test_keychain.retrieve_api_key()
        assert retrieved is None
        assert mock_subproc.call_count == 0, "Security violation: retrieve_api_key invoked subprocess under isolated credentials!"

        # 3. Delete
        test_keychain.vault_file.write_text("IsoSecretKey123", encoding="utf-8")
        test_keychain.delete_api_key()
        assert mock_subproc.call_count == 0, "Security violation: delete_api_key invoked subprocess under isolated credentials!"
        assert not test_keychain.vault_file.exists()

