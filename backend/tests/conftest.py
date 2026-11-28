import os
import pytest
from pathlib import Path
from fastapi.testclient import TestClient
from app.config import Settings
from app.database.connection import Database
from app.database.migrations.runner import MigrationRunner
from app.database.services.backup import BackupService

@pytest.fixture
def temp_db(tmp_path: Path):
    """Provides a clean, isolated SQLite test database with migrations applied."""
    db_file = tmp_path / "test_practicego.sqlite"
    test_db = Database(db_path=db_file)
    
    # Run migrations on the temporary test database
    runner = MigrationRunner(test_db)
    runner.run_migrations()
    
    yield test_db
    
    test_db.close()

@pytest.fixture
def temp_backup_service(temp_db: Database, tmp_path: Path):
    """Provides a BackupService operating on an isolated temporary backup directory."""
    backup_dir = tmp_path / "backups"
    return BackupService(temp_db, backup_dir=backup_dir)

@pytest.fixture
def client(temp_db: Database, monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """Provides a FastAPI test client pointing to the isolated temporary database."""
    import app.database.connection as db_conn_mod
    import app.routers.health as r_health
    import app.routers.terms as r_terms
    import app.routers.subjects as r_subjects
    import app.routers.topics as r_topics
    import app.routers.questions as r_questions
    import app.routers.attempts as r_attempts
    import app.routers.study_sessions as r_study_sessions
    import app.routers.analytics as r_analytics
    import app.routers.backups as r_backups
    import app.routers.quotes as r_quotes
    import app.routers.settings as r_settings
    import app.routers.materials as r_materials
    import app.routers.practice as r_practice
    import app.routers.maths as r_maths
    import app.routers.planner as r_planner
    import app.routers.revision as r_revision
    from app.main import app as fastapi_app

    monkeypatch.setattr(db_conn_mod, "db", temp_db)
    monkeypatch.setattr("app.main.db", temp_db)
    monkeypatch.setattr(r_health, "db", temp_db)
    monkeypatch.setattr(r_terms, "db", temp_db)
    monkeypatch.setattr(r_subjects, "db", temp_db)
    monkeypatch.setattr(r_topics, "db", temp_db)
    monkeypatch.setattr(r_questions, "db", temp_db)
    monkeypatch.setattr(r_attempts, "db", temp_db)
    monkeypatch.setattr(r_study_sessions, "db", temp_db)
    monkeypatch.setattr(r_analytics, "db", temp_db)
    monkeypatch.setattr(r_backups, "db", temp_db)
    monkeypatch.setattr(r_quotes, "db", temp_db)
    monkeypatch.setattr(r_settings, "db", temp_db)
    monkeypatch.setattr(r_materials, "db", temp_db)
    monkeypatch.setattr(r_practice, "db", temp_db)
    monkeypatch.setattr(r_maths, "db", temp_db)
    monkeypatch.setattr(r_planner, "db", temp_db)
    monkeypatch.setattr(r_revision, "db", temp_db)

    # Set backup service backup dir
    test_backup_dir = tmp_path / "backups"
    test_backup_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr("app.config.settings.backup_dir", test_backup_dir)

    # Set materials service materials dir
    test_materials_dir = tmp_path / "materials"
    test_materials_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(test_materials_dir, 0o700)
    monkeypatch.setattr("app.config.settings.materials_dir", test_materials_dir)
    monkeypatch.setattr(r_materials.material_service, "_materials_dir", test_materials_dir)

    from app.services.auth import auth_service

    with TestClient(fastapi_app) as test_client:
        token = auth_service.active_token or auth_service.initialize()
        test_client.headers.update({
            "Authorization": f"Bearer {token}",
            "Origin": "http://127.0.0.1:5173"
        })
        yield test_client
