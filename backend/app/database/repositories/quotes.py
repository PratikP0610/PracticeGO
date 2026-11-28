import uuid
from datetime import datetime, timezone
from typing import Any
from app.database.connection import Database

class QuotesRepository:
    def __init__(self, db: Database):
        self.db = db

    def get_all(self) -> list[dict[str, Any]]:
        conn = self.db.get_connection()
        cursor = conn.execute("SELECT * FROM quotes WHERE is_active = 1;")
        return [dict(r) for r in cursor.fetchall()]

    def get_next_quote(self) -> dict[str, Any]:
        """
        Rotates quotes without repetition until the entire collection has cycled.
        Tracks shown quotes in quote_history.
        """
        conn = self.db.get_connection()
        # Find active quotes not yet in quote_history
        cursor = conn.execute(
            """
            SELECT q.* FROM quotes q
            LEFT JOIN quote_history qh ON q.id = qh.quote_id
            WHERE q.is_active = 1 AND qh.id IS NULL
            ORDER BY RANDOM()
            LIMIT 1;
            """
        )
        row = cursor.fetchone()

        if not row:
            # All quotes have been shown, reset cycle
            with self.db.transaction() as tx_conn:
                tx_conn.execute("DELETE FROM quote_history;")
            cursor = conn.execute("SELECT * FROM quotes WHERE is_active = 1 ORDER BY RANDOM() LIMIT 1;")
            row = cursor.fetchone()

        if not row:
            # Fallback quote if none seeded
            return {
                "id": "q-fallback",
                "text": "Discipline in practice turns effort into skill.",
                "author": "PracticeGO Philosophy",
                "tag": "MASTERY"
            }

        quote = dict(row)
        # Record display
        now_iso = datetime.now(timezone.utc).isoformat()
        qh_id = f"qh_{uuid.uuid4().hex[:8]}"
        with self.db.transaction() as tx_conn:
            tx_conn.execute(
                "INSERT INTO quote_history (id, quote_id, displayed_at) VALUES (?, ?, ?);",
                (qh_id, quote["id"], now_iso)
            )
        return quote

