from datetime import datetime, timezone
from typing import Any
from app.database.connection import Database

class SettingsRepository:
    def __init__(self, db: Database):
        self.db = db

    def get_all(self) -> dict[str, str]:
        conn = self.db.get_connection()
        cursor = conn.execute("SELECT key, value FROM app_settings;")
        return {row["key"]: row["value"] for row in cursor.fetchall()}

    def get(self, key: str, default: str | None = None) -> str | None:
        conn = self.db.get_connection()
        cursor = conn.execute("SELECT value FROM app_settings WHERE key = ?;", (key,))
        row = cursor.fetchone()
        return row[0] if row else default

    def set(self, key: str, value: str) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO app_settings (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at;
                """,
                (key, value, now_iso)
            )

