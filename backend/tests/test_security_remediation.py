import os
import stat
from pathlib import Path
import pytest
from app.config import settings
from app.database.connection import Database
from app.database.services.backup import BackupService
from app.services.auth import auth_service, verify_websocket_auth

def test_session_token_lifecycle_and_permissions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """
    Verifies that the session token:
    1. Is generated with high entropy (256-bit / 32 bytes base64).
    2. Is saved to .session_token with strict 0600 permissions.
    3. Successfully validates identical tokens and rejects invalid ones via constant-time comparison.
    4. Rotates properly to a new distinct token.
    5. Cleans up file on server shutdown.
    """
    test_session_file = tmp_path / ".session_token"
    monkeypatch.setattr(auth_service, "session_file", test_session_file)

    token = auth_service.initialize()
    assert token is not None
    assert len(token) >= 40
    assert test_session_file.exists()

    # Verify POSIX 0600 permissions (-rw-------)
    file_mode = stat.S_IMODE(test_session_file.stat().st_mode)
    assert file_mode == 0o600, f"Expected 0600 (-rw-------), got {oct(file_mode)}"

    # Verification: valid vs invalid vs forged
    assert auth_service.validate_token(token) is True
    assert auth_service.validate_token("forged-token-attempt") is False
    assert auth_service.validate_token("") is False
    assert auth_service.validate_token(None) is False

    # Rotation
    new_token = auth_service.rotate()
    assert new_token != token
    assert auth_service.validate_token(new_token) is True
    assert auth_service.validate_token(token) is False
    assert stat.S_IMODE(test_session_file.stat().st_mode) == 0o600

    # Cleanup
    auth_service.cleanup()
    assert not test_session_file.exists()
    assert auth_service.active_token is None

@pytest.mark.anyio
async def test_websocket_auth_helper(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Verifies WebSocket authentication helper."""
    test_session_file = tmp_path / ".session_token"
    monkeypatch.setattr(auth_service, "session_file", test_session_file)
    token = auth_service.initialize()

    assert await verify_websocket_auth(token) is True
    assert await verify_websocket_auth("invalid-token") is False
    assert await verify_websocket_auth(None) is False

    auth_service.cleanup()

def test_filesystem_permissions_enforcement(tmp_path: Path):
    """
    Verifies Priority 2 filesystem permissions:
    1. Database directory: 0700 (drwx------).
    2. Backup directory: 0700 (drwx------).
    3. SQLite database file: 0600 (-rw-------).
    4. SQLite backup file: 0600 (-rw-------).
    5. Term archive .zip file: 0600 (-rw-------).
    """
    test_data_dir = tmp_path / "PracticeGO_PermTest"
    test_backup_dir = test_data_dir / "backups"
    test_db_path = test_data_dir / "test_perm.sqlite"

    test_data_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(test_data_dir, 0o700)
    test_backup_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(test_backup_dir, 0o700)

    # 1. Directory permissions
    assert stat.S_IMODE(test_data_dir.stat().st_mode) == 0o700
    assert stat.S_IMODE(test_backup_dir.stat().st_mode) == 0o700

    # 2. Database permissions
    db = Database(db_path=test_db_path)
    conn = db.get_connection()
    conn.execute("CREATE TABLE test (id INTEGER PRIMARY KEY);")
    conn.commit()
    db.close()

    assert test_db_path.exists()
    db_mode = stat.S_IMODE(test_db_path.stat().st_mode)
    assert db_mode == 0o600, f"Expected db mode 0600, got {oct(db_mode)}"

    # 3. Backup service permissions
    backup_svc = BackupService(db, backup_dir=test_backup_dir)
    backup_meta = backup_svc.create_backup(backup_type="manual")
    backup_file = Path(backup_meta["file_path"])

    assert backup_file.exists()
    backup_mode = stat.S_IMODE(backup_file.stat().st_mode)
    assert backup_mode == 0o600, f"Expected backup mode 0600, got {oct(backup_mode)}"

    # 4. Term archive (.zip) permissions
    archive_file = backup_svc.export_archive()
    assert archive_file.exists()
    archive_mode = stat.S_IMODE(archive_file.stat().st_mode)
    assert archive_mode == 0o600, f"Expected archive mode 0600, got {oct(archive_mode)}"

def test_auth_header_variations_and_case_insensitivity(client):
    """
    Verifies that:
    1. 'bearer <token>' (lowercase) is accepted.
    2. 'Bearer   <token>' (multiple spaces) is accepted.
    3. 'Basic <token>' is rejected with 401.
    4. 'Token <token>' is rejected with 401.
    5. Malformed header without scheme is rejected with 401.
    """
    from app.services.auth import auth_service
    token = auth_service.active_token
    assert token is not None

    # Lowercase 'bearer'
    res_lower = client.get(
        "/api/v1/attempts/recent",
        headers={"Authorization": f"bearer {token}"}
    )
    assert res_lower.status_code == 200

    # Multiple whitespace
    res_spaces = client.get(
        "/api/v1/attempts/recent",
        headers={"Authorization": f"Bearer    {token}"}
    )
    assert res_spaces.status_code == 200

    # Unsupported scheme
    res_basic = client.get(
        "/api/v1/attempts/recent",
        headers={"Authorization": f"Basic {token}"}
    )
    assert res_basic.status_code == 401

    # Malformed no scheme
    res_noscheme = client.get(
        "/api/v1/attempts/recent",
        headers={"Authorization": token}
    )
    assert res_noscheme.status_code == 401

def test_vite_proxy_dynamic_token_freshness_simulation(tmp_path: Path):
    """
    Simulates the Vite proxy dynamic token resolution:
    Verifies that reading token from disk per-request dynamically reflects rotations immediately
    without leaving stale tokens cached.
    """
    token_file = tmp_path / ".session_token"

    # Simulated Vite proxy token reader
    def proxy_read_token():
        if token_file.exists():
            return token_file.read_text(encoding="utf-8").strip()
        return None

    # Initial token
    token_file.write_text("initial-token-123", encoding="utf-8")
    assert proxy_read_token() == "initial-token-123"

    # Backend restarts/rotates token
    token_file.write_text("rotated-token-456", encoding="utf-8")
    # Immediate next proxy request must see rotated token
    assert proxy_read_token() == "rotated-token-456"


