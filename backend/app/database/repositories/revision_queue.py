"""
Revision Queue Repository (Phase 7).
Manages explainable revision scheduling, intervals, postponements, and resolution.
"""

from datetime import datetime, timedelta, timezone
from typing import Any, List, Optional
from uuid import uuid4
from app.database.connection import Database


class RevisionQueueRepository:
    def __init__(self, db: Database):
        self.db = db

    def _has_enhanced_columns(self, conn) -> bool:
        cur = conn.execute("PRAGMA table_info(revision_queue);")
        cols = {row[1] for row in cur.fetchall()}
        return "interval_days" in cols

    def add_to_queue(
        self,
        question_id: str,
        subject_id: str,
        reason: str = "failed_attempt",
        explanation: Optional[str] = None,
        interval_days: int = 1,
        priority: int = 1
    ) -> dict[str, Any]:
        """Adds a question to the revision queue or updates its scheduled date."""
        now = datetime.now(timezone.utc)
        now_iso = now.isoformat()
        scheduled_for = (now + timedelta(days=interval_days)).isoformat()
        item_id = f"rev_{uuid4().hex[:10]}"

        with self.db.transaction() as conn:
            # Check if active item already exists for this question
            cur = conn.execute(
                "SELECT id FROM revision_queue WHERE question_id = ? AND is_resolved = 0 LIMIT 1;",
                (question_id,)
            )
            existing = cur.fetchone()

            if existing:
                if self._has_enhanced_columns(conn):
                    conn.execute(
                        """
                        UPDATE revision_queue
                        SET review_count = review_count + 1,
                            scheduled_for = ?,
                            explanation = COALESCE(?, explanation),
                            status = 'pending'
                        WHERE id = ?;
                        """,
                        (scheduled_for, explanation, existing[0])
                    )
                else:
                    conn.execute(
                        "UPDATE revision_queue SET scheduled_for = ? WHERE id = ?;",
                        (scheduled_for, existing[0])
                    )
                item_id = existing[0]
            else:
                if self._has_enhanced_columns(conn):
                    conn.execute(
                        """
                        INSERT INTO revision_queue (
                            id, question_id, subject_id, priority, reason, added_at,
                            scheduled_for, is_resolved, interval_days, review_count, status, explanation
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, 0, 'pending', ?);
                        """,
                        (item_id, question_id, subject_id, priority, reason, now_iso, scheduled_for, interval_days, explanation)
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO revision_queue (
                            id, question_id, subject_id, priority, reason, added_at,
                            scheduled_for, is_resolved
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, 0);
                        """,
                        (item_id, question_id, subject_id, priority, reason, now_iso, scheduled_for)
                    )

        return self.get_by_id(item_id)  # type: ignore

    def get_by_id(self, item_id: str) -> dict[str, Any] | None:
        conn = self.db.get_connection()
        query = """
            SELECT r.*, q.title as question_title, q.topic_id, t.title as topic_title
            FROM revision_queue r
            JOIN questions q ON r.question_id = q.id
            LEFT JOIN topics t ON q.topic_id = t.id
            WHERE r.id = ?;
        """
        cur = conn.execute(query, (item_id,))
        row = cur.fetchone()
        return dict(row) if row else None

    def get_pending_revisions(self, subject_id: Optional[str] = None) -> list[dict[str, Any]]:
        conn = self.db.get_connection()
        now_iso = datetime.now(timezone.utc).isoformat()

        query = """
            SELECT r.*, q.title as question_title, q.topic_id, t.title as topic_title
            FROM revision_queue r
            JOIN questions q ON r.question_id = q.id
            LEFT JOIN topics t ON q.topic_id = t.id
            WHERE r.is_resolved = 0
        """
        params: list[Any] = []

        if self._has_enhanced_columns(conn):
            query += " AND (r.status = 'pending' OR (r.status = 'postponed' AND r.postponed_until <= ?))"
            params.append(now_iso)

        if subject_id:
            query += " AND r.subject_id = ?"
            params.append(subject_id)

        query += " ORDER BY r.priority DESC, r.scheduled_for ASC;"
        cur = conn.execute(query, params)
        return [dict(r) for r in cur.fetchall()]

    def postpone_revision(self, item_id: str, days: int = 1) -> dict[str, Any] | None:
        """Postpones revision by N days."""
        now = datetime.now(timezone.utc)
        postponed_until = (now + timedelta(days=days)).isoformat()

        with self.db.transaction() as conn:
            if self._has_enhanced_columns(conn):
                conn.execute(
                    """
                    UPDATE revision_queue
                    SET status = 'postponed',
                        postponed_until = ?,
                        scheduled_for = ?
                    WHERE id = ?;
                    """,
                    (postponed_until, postponed_until, item_id)
                )
            else:
                conn.execute(
                    "UPDATE revision_queue SET scheduled_for = ? WHERE id = ?;",
                    (postponed_until, item_id)
                )
        return self.get_by_id(item_id)

    def dismiss_revision(self, item_id: str) -> dict[str, Any] | None:
        """Dismisses a revision item."""
        now_iso = datetime.now(timezone.utc).isoformat()
        with self.db.transaction() as conn:
            if self._has_enhanced_columns(conn):
                conn.execute(
                    "UPDATE revision_queue SET status = 'dismissed', is_resolved = 1, resolved_at = ? WHERE id = ?;",
                    (now_iso, item_id)
                )
            else:
                conn.execute(
                    "UPDATE revision_queue SET is_resolved = 1, resolved_at = ? WHERE id = ?;",
                    (now_iso, item_id)
                )
        return self.get_by_id(item_id)

    def complete_revision(self, item_id: str) -> dict[str, Any] | None:
        """Marks a revision completed after a successful practice session, advancing spaced interval."""
        now = datetime.now(timezone.utc)
        now_iso = now.isoformat()
        with self.db.transaction() as conn:
            if self._has_enhanced_columns(conn):
                cur = conn.execute("SELECT review_count FROM revision_queue WHERE id = ?;", (item_id,))
                row = cur.fetchone()
                current_count = row[0] if row else 0
                new_count = current_count + 1
                intervals = [1, 3, 7, 14, 30]
                next_interval = intervals[min(new_count, len(intervals) - 1)]

                conn.execute(
                    """
                    UPDATE revision_queue
                    SET status = 'completed',
                        is_resolved = 1,
                        resolved_at = ?,
                        review_count = ?,
                        interval_days = ?
                    WHERE id = ?;
                    """,
                    (now_iso, new_count, next_interval, item_id)
                )
            else:
                conn.execute(
                    "UPDATE revision_queue SET is_resolved = 1, resolved_at = ? WHERE id = ?;",
                    (now_iso, item_id)
                )
        return self.get_by_id(item_id)
