#!/usr/bin/env python3
"""
Verification of failure-safe atomic database restoration in BackupService.
Tests exclusively with disposable databases in temp directory:
1. Valid restoration creates staging copy, validates integrity and foreign keys, and atomically replaces target.
2. Corrupted backup rejection fails during verification without touching live target.
3. Staging failure (e.g., integrity violation in staging) aborts and preserves live target intact.
"""

import os
import sqlite3
import tempfile
from pathlib import Path
from app.database.connection import Database
from app.database.services.backup import BackupService

def test_failure_safe_restoration():
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        live_db_path = tmp_path / "live.sqlite"
        backup_dir = tmp_path / "backups"
        backup_dir.mkdir(parents=True)

        # 1. Initialize live database with valid schema and initial data
        live_db = Database(live_db_path)
        with live_db.transaction() as conn:
            conn.execute("CREATE TABLE users (id TEXT PRIMARY KEY, name TEXT);")
            conn.execute("CREATE TABLE orders (id TEXT PRIMARY KEY, user_id TEXT, FOREIGN KEY(user_id) REFERENCES users(id));")
            conn.execute("INSERT INTO users VALUES ('u1', 'Alice');")
            conn.execute("INSERT INTO orders VALUES ('o1', 'u1');")

        service = BackupService(live_db, backup_dir=backup_dir)

        # 2. Create a verified backup
        meta = service.create_backup(backup_type="manual")
        backup_file = Path(meta["file_path"])
        print(f"Created verified backup: {backup_file.name}")

        # 3. Modify live database
        with live_db.transaction() as conn:
            conn.execute("INSERT INTO users VALUES ('u2', 'Bob');")
            conn.execute("INSERT INTO orders VALUES ('o2', 'u2');")

        with live_db.transaction() as conn:
            user_count = conn.execute("SELECT COUNT(*) FROM users;").fetchone()[0]
        assert user_count == 2, "Expected 2 users before restore"

        # 4. Perform valid restore
        res = service.restore_backup(backup_file.name)
        assert res["status"] == "success"

        # Verify live database was restored to snapshot (1 user)
        with live_db.transaction() as conn:
            user_count = conn.execute("SELECT COUNT(*) FROM users;").fetchone()[0]
            integrity = conn.execute("PRAGMA integrity_check;").fetchone()[0]
            fks = conn.execute("PRAGMA foreign_key_check;").fetchall()

        assert user_count == 1, f"Expected 1 user after restore, got {user_count}"
        assert integrity == "ok"
        assert len(fks) == 0
        print("Test 1 Passed: Valid atomic staging restore succeeded.")

        # 5. Test failure case: Corrupted backup file
        corrupt_backup = backup_dir / "practicego_corrupted.sqlite"
        corrupt_backup.write_bytes(b"CORRUPTED NOT SQLITE CONTENT")

        try:
            service.restore_backup(corrupt_backup.name)
            raise AssertionError("Restore should have failed for corrupted backup")
        except ValueError as e:
            print(f"Test 2 Passed: Corrupted backup properly rejected: {e}")

        # Verify live DB is completely untouched
        with live_db.transaction() as conn:
            user_count = conn.execute("SELECT COUNT(*) FROM users;").fetchone()[0]
            integrity = conn.execute("PRAGMA integrity_check;").fetchone()[0]
        assert user_count == 1
        assert integrity == "ok"
        print("Test 2 Verified: Live database remained completely untouched!")

        # 6. Test failure case: Foreign key violation in staging
        # Create a backup with disabled FKs containing orphan order
        fk_broken_backup = backup_dir / "practicego_fk_broken.sqlite"
        b_conn = sqlite3.connect(str(fk_broken_backup))
        b_conn.execute("PRAGMA foreign_keys = OFF;")
        b_conn.execute("CREATE TABLE users (id TEXT PRIMARY KEY, name TEXT);")
        b_conn.execute("CREATE TABLE orders (id TEXT PRIMARY KEY, user_id TEXT, FOREIGN KEY(user_id) REFERENCES users(id));")
        b_conn.execute("INSERT INTO orders VALUES ('orphan_order', 'non_existent_user');")
        b_conn.commit()
        b_conn.close()

        try:
            service.restore_backup(fk_broken_backup.name)
            raise AssertionError("Restore should have failed due to foreign key violations in staging")
        except ValueError as e:
            print(f"Test 3 Passed: FK violation in staging caught and aborted: {e}")

        # Verify live DB is STILL completely untouched
        with live_db.transaction() as conn:
            user_count = conn.execute("SELECT COUNT(*) FROM users;").fetchone()[0]
            integrity = conn.execute("PRAGMA integrity_check;").fetchone()[0]
            fks = conn.execute("PRAGMA foreign_key_check;").fetchall()
        assert user_count == 1
        assert integrity == "ok"
        assert len(fks) == 0
        print("Test 3 Verified: Live database remained completely untouched despite invalid staging!")

        # Verify no temporary staging files linger
        staging_files = list(tmp_path.glob("*.staging_*"))
        assert len(staging_files) == 0, f"Found lingering staging files: {staging_files}"
        print("Test 4 Passed: Zero lingering staging files.")

        live_db.close()

if __name__ == "__main__":
    test_failure_safe_restoration()
    print("\nALL FAILURE-SAFE RESTORATION TESTS PASSED (100% SUCCESS)")
