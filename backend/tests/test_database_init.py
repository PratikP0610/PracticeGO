import sqlite3
import pytest
from pathlib import Path
from app.database.connection import Database
from app.database.migrations.runner import MigrationRunner

def test_database_initialization(tmp_path: Path):
    """Test 1: Database initializes cleanly with WAL and foreign keys enabled."""
    db_file = tmp_path / "init_test.sqlite"
    test_db = Database(db_path=db_file)
    conn = test_db.get_connection()
    
    assert db_file.exists()
    
    # Check WAL mode
    journal_mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
    assert journal_mode.lower() == "wal"
    
    # Check foreign keys
    fk_status = conn.execute("PRAGMA foreign_keys;").fetchone()[0]
    assert fk_status == 1
    
    # Check integrity
    is_ok, msgs = test_db.check_integrity()
    assert is_ok is True
    assert msgs == ["ok"]
    test_db.close()

def test_database_migrations_idempotency(tmp_path: Path):
    """Test 2: Database migrations apply correctly and are idempotent."""
    db_file = tmp_path / "mig_test.sqlite"
    test_db = Database(db_path=db_file)
    runner = MigrationRunner(test_db)
    
    # First run: should apply 001 and 002
    first_run = runner.run_migrations()
    assert 1 in first_run
    assert 2 in first_run
    
    # Second run: should apply 0 new migrations
    second_run = runner.run_migrations()
    assert len(second_run) == 0
    
    # Verify migration status table
    status = runner.get_status()
    assert len(status) >= 2
    for item in status:
        assert item["is_applied"] is True
        assert item["checksum"] is not None
    test_db.close()

def test_foreign_key_relationships(temp_db: Database):
    """Test 3: Foreign-key constraints strictly prevent invalid relationship insertions."""
    conn = temp_db.get_connection()
    
    # Attempting to insert a subject referencing a non-existent term must fail
    with pytest.raises(sqlite3.IntegrityError):
        with temp_db.transaction() as tx:
            tx.execute(
                """
                INSERT INTO subjects (id, term_id, name, subtitle, accent_color, created_at)
                VALUES ('orphan-sub', 'non-existent-term', 'Ghost Subject', 'Test', '#000', '2026-11-03T00:00:00Z');
                """
            )
            
    # Attempting to insert a question referencing a non-existent subject must fail
    with pytest.raises(sqlite3.IntegrityError):
        with temp_db.transaction() as tx:
            tx.execute(
                """
                INSERT INTO questions (id, subject_id, title, problem_statement, type, difficulty, created_at)
                VALUES ('orphan-q', 'non-existent-sub', 'Ghost Q', 'Problem', 'coding', 'beginner', '2026-11-03T00:00:00Z');
                """
            )

