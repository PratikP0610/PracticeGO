import os
import sqlite3
import logging
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Generator
from app.config import settings

logger = logging.getLogger("practicego.database")

class Database:
    def __init__(self, db_path: Path | None = None):
        self._db_path = db_path
        self._connection: sqlite3.Connection | None = None
        self._lock = threading.RLock()

    @property
    def path(self) -> Path:
        p = self._db_path or settings.resolved_db_path
        return Path(p) if isinstance(p, (str, Path)) else Path(str(p))

    def get_connection(self) -> sqlite3.Connection:
        """Returns or creates the active SQLite connection."""
        if self._connection is None:
            db_file = self.path
            db_file.parent.mkdir(parents=True, exist_ok=True)
            
            logger.info("Opening database at %s", db_file)
            conn = sqlite3.connect(
                str(db_file),
                check_same_thread=False,
                timeout=30.0
            )
            # Row factory for dictionary-like access
            conn.row_factory = sqlite3.Row
            
            # Critical SQLite performance & integrity PRAGMAs
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.execute("PRAGMA synchronous = NORMAL;")
            conn.execute("PRAGMA busy_timeout = 30000;")
            
            self._connection = conn
            self.enforce_permissions()
        return self._connection

    def enforce_permissions(self) -> None:
        """Ensures database and auxiliary WAL/SHM files have strict 0600 permissions."""
        if not self.path.exists():
            return
        for target in [
            self.path,
            self.path.with_name(self.path.name + "-wal"),
            self.path.with_name(self.path.name + "-shm")
        ]:
            if target.exists():
                try:
                    os.chmod(target, 0o600)
                except Exception as e:
                    logger.warning("Failed to enforce 0600 permissions on %s: %s", target, e)

    def close(self) -> None:
        """Safely closes the active SQLite connection."""
        if self._connection is not None:
            try:
                # Flush WAL before closing
                self._connection.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            except Exception as e:
                logger.warning("WAL checkpoint on close failed: %s", e)
            try:
                self._connection.close()
                logger.info("Database connection closed.")
            except Exception as e:
                logger.error("Error closing database connection: %s", e)
            finally:
                self.enforce_permissions()
                self._connection = None

    @contextmanager
    def transaction(self) -> Generator[sqlite3.Connection, None, None]:
        """Context manager for atomic database transactions."""
        with self._lock:
            conn = self.get_connection()
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise

    @contextmanager
    def immediate_transaction(self) -> Generator[sqlite3.Connection, None, None]:
        """Context manager for SQLite immediate write transaction across threads and processes."""
        with self._lock:
            conn = self.get_connection()
            old_isolation = conn.isolation_level
            try:
                conn.isolation_level = None
                conn.execute("BEGIN IMMEDIATE;")
                yield conn
                conn.execute("COMMIT;")
            except Exception:
                try:
                    conn.execute("ROLLBACK;")
                except Exception:
                    pass
                raise
            finally:
                conn.isolation_level = old_isolation

    def check_integrity(self) -> tuple[bool, list[str]]:
        """Runs PRAGMA integrity_check and returns status and messages."""
        conn = self.get_connection()
        cursor = conn.execute("PRAGMA integrity_check;")
        rows = cursor.fetchall()
        messages = [row[0] for row in rows]
        is_ok = len(messages) == 1 and messages[0] == "ok"
        return is_ok, messages

# Singleton application database instance
db = Database()

