import hashlib
import logging
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from app.database.connection import Database

logger = logging.getLogger("practicego.migrations")

# Support both development and PyInstaller frozen bundle environments
if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
    MIGRATIONS_DIR = Path(sys._MEIPASS) / "app" / "database" / "migrations" / "sql"
else:
    MIGRATIONS_DIR = Path(__file__).parent / "sql"

def get_file_checksum(file_path: Path) -> str:
    content = file_path.read_bytes()
    return hashlib.sha256(content).hexdigest()

def is_only_whitespace_and_comments(text: str) -> bool:
    """Checks whether the text consists solely of whitespace and comments."""
    cleaned = re.sub(r'/\*.*?\*/', ' ', text, flags=re.DOTALL)
    cleaned = re.sub(r'--[^\r\n]*', ' ', cleaned)
    return len(cleaned.strip()) == 0

def split_sql_script(script: str) -> list[str]:
    """
    Splits a multi-statement SQL script into individual executable statements using
    Python's native sqlite3.complete_statement().
    Accumulates characters up to each semicolon and verifies if the accumulated buffer
    forms a complete statement. Correctly handles:
    - Semicolons inside single quotes, double quotes, backticks, brackets
    - Semicolons inside line comments and block comments
    - Semicolons inside CREATE TRIGGER ... BEGIN ...; ...; END; blocks (including CASE ... END)
    - Multiple statements on the same line
    - Fails safely if the script ends with an incomplete statement
    """
    statements = []
    buffer = []
    
    i = 0
    n = len(script)
    while i < n:
        c = script[i]
        buffer.append(c)
        
        if c == ';':
            candidate = "".join(buffer)
            if sqlite3.complete_statement(candidate):
                stmt = candidate.strip()
                if stmt:
                    statements.append(stmt)
                buffer = []
        i += 1
        
    remaining = "".join(buffer).strip()
    if remaining:
        if not is_only_whitespace_and_comments(remaining):
            raise ValueError(f"Incomplete SQL statement at end of script (missing terminating semicolon): {remaining[:100]}...")
            
    return statements

class MigrationRunner:
    def __init__(self, database: Database):
        self.db = database

    def init_migration_table(self, conn: sqlite3.Connection) -> None:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                applied_at TEXT NOT NULL,
                checksum TEXT
            );
        """)

    def get_applied_versions(self, conn: sqlite3.Connection) -> dict[int, str]:
        cursor = conn.execute("SELECT version, checksum FROM schema_migrations ORDER BY version;")
        return {row[0]: row[1] for row in cursor.fetchall()}

    def get_current_version(self) -> int:
        """Returns the highest applied migration version or 0 if none applied."""
        conn = self.db.get_connection()
        self.init_migration_table(conn)
        applied = self.get_applied_versions(conn)
        return max(applied.keys()) if applied else 0

    def get_available_migrations(self) -> list[tuple[int, str, Path]]:
        """Returns sorted list of (version, name, file_path)."""
        if not MIGRATIONS_DIR.exists():
            return []
        
        migrations = []
        for file in sorted(MIGRATIONS_DIR.glob("*.sql")):
            parts = file.name.split("_", 1)
            if len(parts) == 2 and parts[0].isdigit():
                version = int(parts[0])
                name = parts[1].replace(".sql", "")
                migrations.append((version, name, file))
        return sorted(migrations, key=lambda m: m[0])

    def run_migrations(self, target_version: int | None = None) -> list[int]:
        """Runs all pending migrations (or up to target_version) atomically with pre-migration backup and returns applied versions."""
        conn = self.db.get_connection()
        self.init_migration_table(conn)
        
        applied = self.get_applied_versions(conn)
        available = self.get_available_migrations()
        
        # Validate checksums on already applied migrations
        for version, name, file_path in available:
            if version in applied:
                checksum = get_file_checksum(file_path)
                prev_checksum = applied[version]
                if prev_checksum and prev_checksum != checksum:
                    logger.warning(
                        "Migration %03d_%s checksum mismatch! Recorded: %s, Current: %s",
                        version, name, prev_checksum, checksum
                    )

        pending = [m for m in available if m[0] not in applied and (target_version is None or m[0] <= target_version)]
        if not pending:
            return []

        # Enforce pre-migration backup creation and integrity verification
        logger.info("Found %d pending migration(s). Creating pre-migration backup...", len(pending))
        from app.database.services.backup import BackupService
        backup_service = BackupService(self.db)
        try:
            backup_meta = backup_service.create_backup(backup_type="automatic")
            backup_file = Path(backup_meta["file_path"])
            is_valid, msgs = backup_service.verify_backup_file(backup_file)
            if not is_valid:
                raise RuntimeError(f"Pre-migration backup failed integrity verification: {msgs}")
            logger.info("Verified pre-migration backup created at %s", backup_file)
        except Exception as e:
            logger.error("Pre-migration backup failed! Aborting all migrations: %s", e)
            raise RuntimeError(f"Migration aborted: pre-migration backup failed: {e}") from e

        newly_applied = []
        for version, name, file_path in pending:
            checksum = get_file_checksum(file_path)
            logger.info("Applying migration %03d: %s...", version, name)
            sql_script = file_path.read_text(encoding="utf-8")
            statements = split_sql_script(sql_script)

            now_iso = datetime.now(timezone.utc).isoformat()
            
            # Atomic transaction per migration using BEGIN IMMEDIATE (never executescript)
            conn.execute("BEGIN IMMEDIATE;")
            try:
                for stmt in statements:
                    conn.execute(stmt)
                conn.execute(
                    "INSERT INTO schema_migrations (version, name, applied_at, checksum) VALUES (?, ?, ?, ?);",
                    (version, name, now_iso, checksum)
                )
                conn.commit()
            except Exception as e:
                logger.error("Error executing migration %03d (%s): %s. Rolling back...", version, name, e)
                conn.rollback()
                raise

            newly_applied.append(version)
            logger.info("Successfully applied migration %03d.", version)

        # Post-migration database integrity check
        is_ok, msgs = self.db.check_integrity()
        if not is_ok:
            raise RuntimeError(f"Database integrity check failed after migrations: {msgs}")

        return newly_applied

    def get_status(self) -> list[dict]:
        """Returns migration status for reporting and diagnostics."""
        conn = self.db.get_connection()
        self.init_migration_table(conn)
        applied = self.get_applied_versions(conn)
        available = self.get_available_migrations()
        
        status = []
        for version, name, file_path in available:
            is_applied = version in applied
            status.append({
                "version": version,
                "name": name,
                "file": file_path.name,
                "is_applied": is_applied,
                "checksum": get_file_checksum(file_path)
            })
        return status

