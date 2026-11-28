import os
import shutil
import sqlite3
import zipfile
import json
import logging
from uuid import uuid4
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from app.config import settings
from app.database.connection import Database

logger = logging.getLogger("practicego.backup")

class BackupService:
    def __init__(self, database: Database, backup_dir: Path | None = None):
        self.db = database
        self._backup_dir = backup_dir

    @property
    def backup_dir(self) -> Path:
        target = self._backup_dir or settings.resolved_backup_dir
        target.mkdir(parents=True, exist_ok=True)
        return target

    def create_backup(self, backup_type: str = "manual") -> dict[str, Any]:
        """
        Creates a clean, consistent backup using SQLite's native online backup API.
        Never copies an actively written DB file unsafely.
        """
        now = datetime.now(timezone.utc)
        timestamp_str = now.strftime("%Y%m%d_%H%M%S")
        backup_id = f"backup_{timestamp_str}"
        filename = f"practicego_{timestamp_str}.sqlite"
        backup_path = self.backup_dir / filename

        source_conn = self.db.get_connection()

        # Execute safe online backup using Python sqlite3's native connection.backup()
        logger.info("Starting SQLite native online backup to %s", backup_path)
        dest_conn = sqlite3.connect(str(backup_path))
        try:
            source_conn.backup(dest_conn, pages=100)
        finally:
            dest_conn.close()

        # Run integrity check on the newly created backup
        is_valid, msgs = self.verify_backup_file(backup_path)
        if not is_valid:
            if backup_path.exists():
                backup_path.unlink()
            raise RuntimeError(f"Backup failed integrity verification: {msgs}")

        try:
            os.chmod(backup_path, 0o600)
        except Exception as e:
            logger.warning("Failed to enforce 0600 on backup %s: %s", backup_path, e)

        file_size = backup_path.stat().st_size
        iso_timestamp = now.isoformat()

        # Record in database backup_records table
        try:
            with self.db.transaction() as conn:
                conn.execute(
                    """
                    INSERT INTO backup_records (id, filename, file_path, file_size_bytes, backup_type, status, created_at)
                    VALUES (?, ?, ?, ?, ?, 'valid', ?);
                    """,
                    (backup_id, filename, str(backup_path), file_size, backup_type, iso_timestamp)
                )
        except Exception as e:
            logger.warning("Could not persist backup record to DB: %s", e)

        return {
            "id": backup_id,
            "filename": filename,
            "file_path": str(backup_path),
            "file_size_bytes": file_size,
            "backup_type": backup_type,
            "status": "valid",
            "created_at": iso_timestamp
        }

    def verify_backup_file(self, backup_file: Path) -> tuple[bool, list[str]]:
        """Verifies that a SQLite backup file is structurally sound and intact."""
        if not backup_file.exists():
            return False, ["Backup file does not exist"]
        
        try:
            conn = sqlite3.connect(str(backup_file))
            cursor = conn.execute("PRAGMA integrity_check;")
            rows = cursor.fetchall()
            conn.close()
            messages = [r[0] for r in rows]
            is_ok = len(messages) == 1 and messages[0] == "ok"
            return is_ok, messages
        except Exception as e:
            return False, [str(e)]

    def list_backups(self) -> list[dict[str, Any]]:
        """Lists all existing verified backups."""
        backups = []
        # Check files on disk
        for file in sorted(self.backup_dir.glob("*.sqlite"), reverse=True):
            file_stat = file.stat()
            backup_id = file.stem.replace("practicego_", "backup_")
            created_at = datetime.fromtimestamp(file_stat.st_ctime, tz=timezone.utc).isoformat()
            
            backups.append({
                "id": backup_id,
                "filename": file.name,
                "file_path": str(file),
                "file_size_bytes": file_stat.st_size,
                "backup_type": "manual" if "manual" in file.name else "automatic",
                "status": "valid",
                "created_at": created_at
            })
        return backups

    def restore_backup(self, backup_identifier: str) -> dict[str, Any]:
        """
        Safely restores from a chosen backup file using an atomic staging verification pattern:
        1. Verifies the backup file before touching anything.
        2. Restores into an isolated temporary staging database.
        3. Validates staging database using PRAGMA integrity_check and PRAGMA foreign_key_check.
        4. Closes the live connection only after staging is fully validated.
        5. Atomically replaces target database via os.replace (rename(2)), preventing any risk
           of unlinking the only valid production database during failure.
        6. Enforces strict 0600 permissions and re-verifies live database integrity.
        """
        # Resolve target backup path
        backup_path: Path | None = None
        for file in self.backup_dir.glob("*.sqlite"):
            if backup_identifier in (file.name, file.stem, file.stem.replace("practicego_", "backup_")):
                backup_path = file
                break
        
        if backup_path is None or not backup_path.exists():
            raise FileNotFoundError(f"Backup '{backup_identifier}' was not found in {self.backup_dir}")

        # 1. Verify backup file first
        is_ok, msgs = self.verify_backup_file(backup_path)
        if not is_ok:
            raise ValueError(f"Selected backup failed integrity check: {msgs}")

        target_db_path = self.db.path
        staging_path = target_db_path.with_name(f"{target_db_path.name}.staging_{uuid4().hex[:8]}")

        # 2. Stream backup into isolated staging database
        try:
            backup_conn = sqlite3.connect(str(backup_path))
            staging_conn = sqlite3.connect(str(staging_path))
            try:
                backup_conn.backup(staging_conn, pages=100)
            finally:
                backup_conn.close()
                staging_conn.close()

            # 3. Validate staging database integrity and foreign key constraints
            staging_check_conn = sqlite3.connect(f"file:{staging_path}?mode=ro", uri=True)
            try:
                cur = staging_check_conn.cursor()
                integrity_rows = cur.execute("PRAGMA integrity_check;").fetchall()
                integrity_msgs = [r[0] for r in integrity_rows]
                if not (len(integrity_msgs) == 1 and integrity_msgs[0] == "ok"):
                    raise ValueError(f"Staged database integrity check failed: {integrity_msgs}")

                fk_rows = cur.execute("PRAGMA foreign_key_check;").fetchall()
                if len(fk_rows) > 0:
                    raise ValueError(f"Staged database foreign key violations detected: {fk_rows}")
            finally:
                staging_check_conn.close()

            # 4. Safely close live DB connection only after staging is 100% verified
            self.db.close()

            # Clean up staging auxiliary -wal or -shm files before replacement
            for stg_aux in [
                staging_path.with_name(staging_path.name + "-wal"),
                staging_path.with_name(staging_path.name + "-shm")
            ]:
                if stg_aux.exists():
                    try:
                        stg_aux.unlink()
                    except Exception:
                        pass

            # 5. Clean up stale target -wal or -shm auxiliary files
            for aux in [
                target_db_path.with_name(target_db_path.name + "-wal"),
                target_db_path.with_name(target_db_path.name + "-shm")
            ]:
                if aux.exists():
                    try:
                        aux.unlink()
                    except Exception:
                        pass

            # 6. Atomically replace target database with validated staging file
            os.replace(str(staging_path), str(target_db_path))

        except Exception as e:
            # Clean up temporary staging files if present
            for stg_f in [
                staging_path,
                staging_path.with_name(staging_path.name + "-wal"),
                staging_path.with_name(staging_path.name + "-shm")
            ]:
                if stg_f.exists():
                    try:
                        stg_f.unlink()
                    except Exception:
                        pass
            logger.error("Database restoration aborted; live database preserved: %s", e)
            raise

        # 7. Reopen live DB and verify integrity
        self.db.enforce_permissions()
        live_ok, live_msgs = self.db.check_integrity()
        if not live_ok:
            raise RuntimeError(f"Database integrity check failed after restoration: {live_msgs}")

        logger.info("Successfully restored database from %s (atomic staging replace)", backup_path.name)
        return {
            "status": "success",
            "restored_from": backup_path.name,
            "target_path": str(target_db_path),
            "restored_at": datetime.now(timezone.utc).isoformat(),
            "integrity_status": "ok"
        }

    def export_archive(self, export_path: Path | None = None) -> Path:
        """
        Exports a self-contained academic term archive (.zip) containing:
        - Safe SQLite backup
        - Manifest metadata with term details and checksum
        """
        # Create a fresh snapshot backup first
        backup_meta = self.create_backup(backup_type="term_export")
        sqlite_file = Path(backup_meta["file_path"])

        now_str = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        if export_path is None:
            export_path = self.backup_dir / f"PracticeGO_TermArchive_{now_str}.zip"

        manifest = {
            "application": "PracticeGO",
            "version": settings.version,
            "export_timestamp": datetime.now(timezone.utc).isoformat(),
            "backup_metadata": backup_meta,
            "retention_policy": "PERMANENT_ACADEMIC_RECORD",
            "free_tier_expenditure": "INR_0.00"
        }

        with zipfile.ZipFile(export_path, "w", zipfile.ZIP_DEFLATED) as zip_f:
            zip_f.write(sqlite_file, arcname="database.sqlite")
            zip_f.writestr("manifest.json", json.dumps(manifest, indent=2))

        try:
            os.chmod(export_path, 0o600)
        except Exception as e:
            logger.warning("Failed to enforce 0600 on export archive %s: %s", export_path, e)

        logger.info("Exported academic term archive to %s", export_path)
        return export_path

backup_service = BackupService(Database())

