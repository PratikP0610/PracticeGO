import sqlite3
from datetime import datetime, timezone
from typing import Any
from app.database.connection import Database
from app.models.schemas import TermCreate, TermResponse

class TermsRepository:
    def __init__(self, db: Database):
        self.db = db

    def get_all(self) -> list[dict[str, Any]]:
        conn = self.db.get_connection()
        cursor = conn.execute("SELECT * FROM terms ORDER BY created_at DESC;")
        return [dict(row) for row in cursor.fetchall()]

    def get_active(self) -> dict[str, Any] | None:
        conn = self.db.get_connection()
        cursor = conn.execute("SELECT * FROM terms WHERE is_active = 1 LIMIT 1;")
        row = cursor.fetchone()
        return dict(row) if row else None

    def get_by_id(self, term_id: str) -> dict[str, Any] | None:
        conn = self.db.get_connection()
        cursor = conn.execute("SELECT * FROM terms WHERE id = ?;", (term_id,))
        row = cursor.fetchone()
        return dict(row) if row else None

    def create(self, term: TermCreate) -> dict[str, Any]:
        now_iso = datetime.now(timezone.utc).isoformat()
        with self.db.transaction() as conn:
            if term.is_active:
                conn.execute("UPDATE terms SET is_active = 0;")
            conn.execute(
                """
                INSERT INTO terms (id, name, start_date, end_date, is_active, created_at)
                VALUES (?, ?, ?, ?, ?, ?);
                """,
                (term.id, term.name, term.start_date, term.end_date, 1 if term.is_active else 0, now_iso)
            )
        return self.get_by_id(term.id) # type: ignore

