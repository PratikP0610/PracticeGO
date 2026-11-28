import pytest
from fastapi.testclient import TestClient

def test_health_endpoint(client: TestClient):
    """Verifies health check endpoint returns 200 and healthy database status."""
    res = client.get("/api/v1/health")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "healthy"
    assert data["database_connected"] is True
    assert data["database_integrity"] == "ok"
    assert data["free_tier_enforced"] is True

def test_invalid_input_handling(client: TestClient):
    """
    Test 12: Invalid input handling.
    FastAPI and Pydantic validation rejects malformed requests with 422,
    missing entities with 404, duplicate IDs with 409, and invalid values with 400.
    """
    # 1. Invalid JSON body missing required fields -> 422 Unprocessable Entity
    res = client.post("/api/v1/attempts", json={"invalid_field": 123})
    assert res.status_code == 422
    
    # 2. Invalid attempt_type enum -> 422
    res = client.post(
        "/api/v1/attempts",
        json={
            "question_id": "q-ips-4",
            "subject_id": "ips",
            "attempt_type": "invalid_mode",
            "is_correct": True
        }
    )
    assert res.status_code == 422

    # 3. Non-existent subject retrieval -> 404
    res = client.get("/api/v1/subjects/non-existent-subject-id")
    assert res.status_code == 404
    assert "not found" in res.json()["detail"].lower()

    # 4. Duplicate term creation -> 409 Conflict
    res = client.post(
        "/api/v1/terms",
        json={
            "id": "term-1-fall-2026", # Already exists from seed
            "name": "Duplicate Term",
            "is_active": False
        }
    )
    assert res.status_code == 409

    # 5. Invalid topic status -> 400 Bad Request
    res = client.patch(
        "/api/v1/topics/top-ips-1/status",
        json={"learning_status": "super_mastered_invalid"}
    )
    assert res.status_code == 400

def test_dashboard_summary_endpoint(client: TestClient):
    """Verifies aggregate dashboard summary endpoint."""
    res = client.get("/api/v1/analytics/dashboard")
    assert res.status_code == 200
    data = res.json()
    assert data["active_term"] is not None
    assert len(data["subjects"]) >= 3
    assert data["daily_target"] is not None
    assert data["quote"] is not None
    assert "text" in data["quote"]
    assert data["free_tier_status"]["is_free_tier_enforced"] is True
    assert data["free_tier_status"]["expenditure_inr"] == 0.0

def test_backup_and_restore_api(client: TestClient):
    """Verifies backup creation, listing, and restoration via API."""
    # Create backup via API
    create_res = client.post("/api/v1/backups")
    assert create_res.status_code == 201
    backup_data = create_res.json()
    assert backup_data["status"] == "valid"
    backup_id = backup_data["id"]

    # List backups via API
    list_res = client.get("/api/v1/backups")
    assert list_res.status_code == 200
    assert len(list_res.json()) >= 1

    # Restore via API
    restore_res = client.post("/api/v1/backups/restore", json={"backup_id": backup_id})
    assert restore_res.status_code == 200
    assert restore_res.json()["status"] == "success"

def test_gemini_api_key_secure_keychain_storage_and_masking(client: TestClient, monkeypatch, tmp_path):
    """
    CRITICAL SECURITY CHECK (Item 3):
    Verifies that Gemini API key:
    1. Is stored securely via KeychainService.
    2. Is NEVER exposed in raw form in any API response.
    3. Is masked (e.g. AIza••••••••cret) in preview responses.
    4. Isolated in test environment to NEVER overwrite host macOS Keychain.
    """
    raw_secret_key = "AIzaSySecretTestKeyPracticeGO987654321"

    # Isolate vault to temporary path and prevent subprocess mutating live macOS Keychain
    from app.services.keychain import keychain_service
    test_vault = tmp_path / ".vault"
    monkeypatch.setattr(keychain_service, "vault_file", test_vault)
    monkeypatch.setattr("subprocess.run", lambda *args, **kwargs: type("SubprocessResult", (), {"returncode": 1, "stdout": "", "stderr": ""})())

    # 1. Configure the key via the secure endpoint
    res = client.post("/api/v1/settings/api-key", json={"api_key": raw_secret_key})
    assert res.status_code == 200
    data = res.json()
    assert data["has_key"] is True
    assert raw_secret_key not in res.text, "CRITICAL LEAK: Raw API key was exposed in response body!"
    assert data["preview"] == "AIza••••••••4321"

    # 2. Query status endpoint - must NOT return raw key
    status_res = client.get("/api/v1/settings/api-key")
    assert status_res.status_code == 200
    status_data = status_res.json()
    assert status_data["has_key"] is True
    assert raw_secret_key not in status_res.text, "CRITICAL LEAK: Raw API key was exposed in status response!"
    assert "••••••••" in status_data["preview"]

    # 3. Query all settings - must NOT return raw key
    all_settings_res = client.get("/api/v1/settings")
    assert all_settings_res.status_code == 200
    assert raw_secret_key not in all_settings_res.text, "CRITICAL LEAK: Raw API key found in settings dictionary!"
    assert all_settings_res.json().get("KEYCHAIN_CONFIGURED") == "true"

def test_settings_test_gemini_endpoint_live_probe(client: TestClient, monkeypatch):
    """Verifies POST /api/v1/settings/test-gemini dispatches real probe and maps responses."""
    import json
    from unittest.mock import patch, MagicMock

    # 1. Missing API key returns has_key=False
    with patch("app.services.keychain.KeychainService.retrieve_api_key", return_value=None):
        res = client.post("/api/v1/settings/test-gemini")
        assert res.status_code == 200
        data = res.json()
        assert data["success"] is False
        assert data["has_key"] is False
        assert "not configured" in data["error_message"].lower()

    # 2. Successful 200 response from Gemini 3.8 Flash
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.text = json.dumps({"candidates": [{"content": {"parts": [{"text": '{"status": "ok"}'}]}}]})

    with patch("app.services.keychain.KeychainService.retrieve_api_key", return_value="AIzaSyDummyKeyTest12345"), \
         patch("app.services.providers.gemini_provider.httpx.Client") as mock_client_cls:
        mock_client_cls.return_value.__enter__.return_value.post.return_value = mock_resp
        res = client.post("/api/v1/settings/test-gemini")
        assert res.status_code == 200
        data = res.json()
        assert data["success"] is True
        assert data["has_key"] is True
        assert data["model"] == "gemini-3.8-flash"
        assert "Connected to Google Gemini 3.8 Flash" in data["message"]

    # 3. Quota 429 response mapped cleanly
    mock_429 = MagicMock()
    mock_429.status_code = 429
    mock_429.text = json.dumps({"error": {"message": "Quota exceeded for model gemini-3.8-flash: 20 req/day limit."}})

    with patch("app.services.keychain.KeychainService.retrieve_api_key", return_value="AIzaSyDummyKeyTest12345"), \
         patch("app.services.providers.gemini_provider.httpx.Client") as mock_client_cls:
        mock_client_cls.return_value.__enter__.return_value.post.return_value = mock_429
        res = client.post("/api/v1/settings/test-gemini")
        assert res.status_code == 200
        data = res.json()
        assert data["success"] is False
        assert data["is_quota_error"] is True
        assert "quota" in data["error_message"].lower()

def test_fastapi_loopback_security_and_client_isolation(client: TestClient):
    """
    CRITICAL SECURITY VERIFICATION (Priority 1):
    Verifies the hardened loopback authentication model:
    1. Public health check probe is accessible without authentication.
    2. Requests to protected endpoints without Bearer token return 401 Unauthorized.
    3. Requests with invalid or forged Bearer tokens return 401 Unauthorized.
    4. Spoofed static headers (X-PracticeGO-Client) without token return 401 Unauthorized.
    5. Spoofed Origin header (http://localhost:5173) without token returns 401 Unauthorized.
    6. Unauthorized Origin headers (http://malicious-site.com) return 403 Forbidden.
    7. Requests with valid Bearer token return 200 OK.
    8. Token rotation revokes previous token and accepts new token.
    """
    from app.main import app as fastapi_app
    from app.services.auth import auth_service

    raw_client = TestClient(fastapi_app)

    # 1. Health check is accessible publicly
    health_res = raw_client.get("/api/v1/health")
    assert health_res.status_code == 200

    # 2. Missing token -> 401 Unauthorized
    blocked_attempts = raw_client.get("/api/v1/attempts/recent")
    assert blocked_attempts.status_code == 401
    assert "Unauthorized" in blocked_attempts.json()["detail"]

    # 3. Invalid/forged token -> 401 Unauthorized
    forged_token_res = raw_client.get(
        "/api/v1/attempts/recent",
        headers={"Authorization": "Bearer forged-invalid-token-12345"}
    )
    assert forged_token_res.status_code == 401

    # 4. Spoofed static header without token -> 401 Unauthorized (verifies static bypass removal)
    static_spoof_res = raw_client.get(
        "/api/v1/attempts/recent",
        headers={"X-PracticeGO-Client": "desktop-app"}
    )
    assert static_spoof_res.status_code == 401

    # 5. Spoofed whitelisted Origin without token -> 401 Unauthorized (verifies Origin bypass removal)
    origin_spoof_res = raw_client.get(
        "/api/v1/attempts/recent",
        headers={"Origin": "http://localhost:5173"}
    )
    assert origin_spoof_res.status_code == 401

    # 6. Unauthorized foreign Origin -> 403 Forbidden
    evil_origin_res = raw_client.get(
        "/api/v1/attempts/recent",
        headers={
            "Origin": "http://malicious-domain.com",
            "Authorization": f"Bearer {auth_service.active_token}"
        }
    )
    assert evil_origin_res.status_code == 403
    assert "Origin is not permitted" in evil_origin_res.json()["detail"]

    # 7. Valid token with whitelisted Origin -> 200 OK
    valid_res = raw_client.get(
        "/api/v1/attempts/recent",
        headers={
            "Origin": "http://localhost:5173",
            "Authorization": f"Bearer {auth_service.active_token}"
        }
    )
    assert valid_res.status_code == 200

    # 8. Token rotation: old token is revoked, new token is required
    old_token = auth_service.active_token
    new_token = auth_service.rotate()
    assert old_token != new_token

    # Old token fails
    old_token_res = raw_client.get(
        "/api/v1/attempts/recent",
        headers={"Authorization": f"Bearer {old_token}"}
    )
    assert old_token_res.status_code == 401

    # New token succeeds
    new_token_res = raw_client.get(
        "/api/v1/attempts/recent",
        headers={"Authorization": f"Bearer {new_token}"}
    )
    assert new_token_res.status_code == 200


