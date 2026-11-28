import zipfile
import json
import pytest
from pathlib import Path
from app.database.connection import Database
from app.database.services.backup import BackupService
from app.database.repositories.attempts import AttemptsRepository
from app.models.schemas import AttemptCreate

def test_backup_creation_and_integrity(temp_db: Database, temp_backup_service: BackupService):
    """
    Test 10: Automatic/manual backup creation using SQLite native backup API
    and structural integrity verification.
    """
    # Create a backup
    backup_meta = temp_backup_service.create_backup(backup_type="manual")
    assert backup_meta["status"] == "valid"
    assert backup_meta["file_size_bytes"] > 0
    
    backup_file = Path(backup_meta["file_path"])
    assert backup_file.exists()
    
    # Run independent integrity check on the backup file
    is_ok, msgs = temp_backup_service.verify_backup_file(backup_file)
    assert is_ok is True
    assert msgs == ["ok"]
    
    # Verify backup listing returns the backup
    all_backups = temp_backup_service.list_backups()
    assert len(all_backups) >= 1
    assert any(b["filename"] == backup_file.name for b in all_backups)

def test_database_restoration_safety(temp_db: Database, temp_backup_service: BackupService):
    """
    Test 11: Database restoration from verified backup.
    Guarantees that state can be restored safely without partial corruption.
    """
    # State A: Take baseline backup
    backup_meta = temp_backup_service.create_backup(backup_type="manual")
    backup_id = backup_meta["id"]

    # State B: Modify live database by adding a new attempt
    repo = AttemptsRepository(temp_db)
    new_att = repo.record_attempt(
        AttemptCreate(
            question_id="q-ips-4",
            subject_id="ips",
            attempt_type="coding",
            submitted_code="// state B submission",
            is_correct=True
        )
    )
    att_id = new_att["id"]
    assert repo.get_by_id(att_id) is not None

    # Restore from State A
    restore_res = temp_backup_service.restore_backup(backup_id)
    assert restore_res["status"] == "success"
    assert restore_res["integrity_status"] == "ok"

    # Verify that State B attempt is gone, reverting to State A
    restored_repo = AttemptsRepository(temp_db)
    assert restored_repo.get_by_id(att_id) is None

def test_export_term_archive(temp_db: Database, temp_backup_service: BackupService, tmp_path: Path):
    """Test self-contained academic term export archive (.zip)."""
    export_target = tmp_path / "Test_Archive.zip"
    archive_file = temp_backup_service.export_archive(export_path=export_target)
    
    assert archive_file.exists()
    assert zipfile.is_zipfile(archive_file)
    
    with zipfile.ZipFile(archive_file, "r") as zf:
        namelist = zf.namelist()
        assert "database.sqlite" in namelist
        assert "manifest.json" in namelist
        
        manifest_raw = zf.read("manifest.json").decode("utf-8")
        manifest = json.loads(manifest_raw)
        assert manifest["application"] == "PracticeGO"
        assert manifest["retention_policy"] == "PERMANENT_ACADEMIC_RECORD"
        assert manifest["free_tier_expenditure"] == "INR_0.00"

