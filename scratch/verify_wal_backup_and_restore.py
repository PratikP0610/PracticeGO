"""
Verification of SQLite Online Backup and Restore under Active WAL Mode.
Tests:
1. Live database with WAL mode and un-checkpointed commits.
2. Creating an online backup using BackupService (sqlite3.backup API).
3. Verifying that the backup file is fully standalone, intact, and includes all un-checkpointed commits.
4. Simulating a restore onto a fresh/corrupted database using restore_backup().
5. Verifying integrity check, foreign key check, and record parity post-restore.
"""

import os
import sys
import shutil
import tempfile
import sqlite3
from pathlib import Path

# Add backend to path
backend_dir = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(backend_dir))

from app.database.connection import Database
from app.database.services.backup import BackupService
from app.database.migrations.runner import MigrationRunner

def test_wal_backup_and_restore_cycle():
    with tempfile.TemporaryDirectory(prefix="pg_wal_backup_test_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        live_db_path = tmp_path / "live.sqlite"
        backup_dir = tmp_path / "backups"
        backup_dir.mkdir(parents=True, exist_ok=True)

        # 1. Copy production DB to live_db_path
        prod_db = Path("/Users/pratikpradeshi/Library/Application Support/PracticeGO/practicego.sqlite")
        shutil.copy2(prod_db, live_db_path)

        live_db = Database(db_path=live_db_path)
        backup_service = BackupService(live_db, backup_dir=backup_dir)

        # Check baseline record counts
        conn = live_db.get_connection()
        t_before = conn.execute("SELECT count(*) FROM topics;").fetchone()[0]
        a_before = conn.execute("SELECT count(*) FROM attempts;").fetchone()[0]
        q_before = conn.execute("SELECT count(*) FROM questions;").fetchone()[0]
        v_before = conn.execute("SELECT max(version) FROM schema_migrations;").fetchone()[0]
        print(f"Baseline Live DB: Topics={t_before}, Attempts={a_before}, Questions={q_before}, MaxVersion={v_before}")

        # 2. Simulate active WAL writes without checkpointing
        # Insert a new record into attempts while in WAL mode
        with live_db.transaction() as tx:
            tx.execute(
                """
                INSERT INTO attempts (
                    id, question_id, subject_id, submitted_code, is_correct, score_percent,
                    runtime_ms, memory_mb, attempt_type, attempted_at
                ) VALUES ('att_wal_test_1', 'q-ips-4', 'ips', '// wal commit', 1, 100.0, 10.0, 5.0, 'coding', '2026-11-05T10:00:00Z');
                """
            )
        # Note: In SQLite WAL mode, this write goes into live.sqlite-wal.
        wal_file = live_db_path.with_name(live_db_path.name + "-wal")
        print(f"WAL file exists: {wal_file.exists()} (size={wal_file.stat().st_size if wal_file.exists() else 0} bytes)")

        # 3. Create Online Backup via BackupService (sqlite3.backup API)
        # This captures both the main DB and active WAL changes atomically
        backup_record = backup_service.create_backup(backup_type="manual")
        backup_file = Path(backup_record["file_path"])
        print(f"Backup created at: {backup_file} (size={backup_record['file_size_bytes']} bytes)")

        # 4. Verify backup file independently
        is_ok, msgs = backup_service.verify_backup_file(backup_file)
        assert is_ok, f"Backup integrity failed: {msgs}"
        print(f"Backup file PRAGMA integrity_check: {msgs[0]}")

        # Check that the un-checkpointed WAL write is present in the backup
        b_conn = sqlite3.connect(str(backup_file))
        cur = b_conn.cursor()
        cur.execute("SELECT count(*) FROM attempts WHERE id = 'att_wal_test_1';")
        has_wal_commit = cur.fetchone()[0] == 1
        assert has_wal_commit, "Un-checkpointed WAL write must be captured by sqlite3.backup!"
        print(f"Un-checkpointed WAL commit captured in backup: {has_wal_commit}")
        b_conn.close()

        # 5. Now corrupt or replace live database to test restoration
        print("\nSimulating disaster: Corrupting live database...")
        live_db.close()
        live_db_path.write_bytes(b"CORRUPTED TRASH DATA THAT CANNOT BE READ AS SQLITE")

        # 6. Restore from backup
        print("Restoring live database from backup using BackupService.restore_backup()...")
        restore_result = backup_service.restore_backup(backup_record["id"])
        print(f"Restore result: {restore_result}")

        # 7. Verify restored database integrity, foreign keys, and records
        restored_ok, restored_msgs = live_db.check_integrity()
        assert restored_ok, f"Restored DB failed integrity check: {restored_msgs}"

        r_conn = live_db.get_connection()
        fk_errors = r_conn.execute("PRAGMA foreign_key_check;").fetchall()
        assert len(fk_errors) == 0, f"Restored DB has FK errors: {fk_errors}"

        t_after = r_conn.execute("SELECT count(*) FROM topics;").fetchone()[0]
        a_after = r_conn.execute("SELECT count(*) FROM attempts;").fetchone()[0]
        q_after = r_conn.execute("SELECT count(*) FROM questions;").fetchone()[0]
        v_after = r_conn.execute("SELECT max(version) FROM schema_migrations;").fetchone()[0]

        print(f"Restored Live DB: Topics={t_after}, Attempts={a_after}, Questions={q_after}, MaxVersion={v_after}")
        assert t_after == t_before
        assert a_after == a_before + 1  # includes the WAL-committed attempt
        assert q_after == q_before
        assert v_after == v_before
        print("\nAll WAL backup and restoration assertions PASSED successfully!")

if __name__ == "__main__":
    test_wal_backup_and_restore_cycle()
