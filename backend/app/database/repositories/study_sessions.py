"""
Study Sessions Repository (Phase 7 Enhanced).
Manages lifecycle: start, pause, resume, complete, abandon, and historical retrieval.
Maintains backward compatibility with Migration 004 schema.
"""

import uuid
from datetime import datetime, timezone
from typing import Any, List, Optional
from app.database.connection import Database
from app.models.schemas import (
    StudySessionCompleteRequest,
    StudySessionCreate,
    StudySessionStartRequest,
)


class StudySessionsRepository:
    def __init__(self, db: Database):
        self.db = db

    def _has_enhanced_columns(self, conn) -> bool:
        cur = conn.execute("PRAGMA table_info(study_sessions);")
        cols = {row[1] for row in cur.fetchall()}
        return "active_duration_seconds" in cols

    def start_session(self, req: StudySessionStartRequest) -> dict[str, Any]:
        """Starts a new study session."""
        now = datetime.now(timezone.utc)
        session_id = f"sess_{now.strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:6]}"
        now_iso = now.isoformat()

        with self.db.transaction() as conn:
            # If an existing session is currently active or paused, mark it abandoned
            if self._has_enhanced_columns(conn):
                conn.execute(
                    "UPDATE study_sessions SET status = 'abandoned', ended_at = ? WHERE status IN ('active', 'paused');",
                    (now_iso,)
                )
                conn.execute(
                    """
                    INSERT INTO study_sessions (
                        id, subject_id, topic_id, subtopic_id, started_at, ended_at,
                        duration_seconds, active_duration_seconds, paused_duration_seconds,
                        questions_attempted, questions_passed, questions_failed,
                        coding_submissions_count, status, notes
                    ) VALUES (?, ?, ?, ?, ?, NULL, 0, 0, 0, 0, 0, 0, 0, 'active', ?);
                    """,
                    (session_id, req.subject_id, req.topic_id, req.subtopic_id, now_iso, req.notes)
                )
            else:
                conn.execute(
                    """
                    INSERT INTO study_sessions (
                        id, subject_id, started_at, ended_at, duration_seconds,
                        questions_attempted, questions_passed, notes
                    ) VALUES (?, ?, ?, NULL, 0, 0, 0, ?);
                    """,
                    (session_id, req.subject_id, now_iso, req.notes)
                )

        return self.get_by_id(session_id)  # type: ignore

    def pause_session(self, session_id: str, active_duration_seconds: int) -> dict[str, Any] | None:
        """Pauses an active study session."""
        with self.db.transaction() as conn:
            if self._has_enhanced_columns(conn):
                conn.execute(
                    """
                    UPDATE study_sessions
                    SET status = 'paused',
                        active_duration_seconds = ?,
                        duration_seconds = ?
                    WHERE id = ?;
                    """,
                    (active_duration_seconds, active_duration_seconds, session_id)
                )
            else:
                conn.execute(
                    "UPDATE study_sessions SET duration_seconds = ? WHERE id = ?;",
                    (active_duration_seconds, session_id)
                )
        return self.get_by_id(session_id)

    def resume_session(self, session_id: str, paused_duration_seconds: int) -> dict[str, Any] | None:
        """Resumes a paused study session."""
        with self.db.transaction() as conn:
            if self._has_enhanced_columns(conn):
                conn.execute(
                    """
                    UPDATE study_sessions
                    SET status = 'active',
                        paused_duration_seconds = paused_duration_seconds + ?
                    WHERE id = ?;
                    """,
                    (paused_duration_seconds, session_id)
                )
        return self.get_by_id(session_id)

    def complete_session(self, session_id: str, req: StudySessionCompleteRequest) -> dict[str, Any] | None:
        """Completes a study session, persisting final active duration and performance."""
        now_iso = datetime.now(timezone.utc).isoformat()
        total_duration = req.active_duration_seconds

        with self.db.transaction() as conn:
            if self._has_enhanced_columns(conn):
                conn.execute(
                    """
                    UPDATE study_sessions
                    SET ended_at = ?,
                        duration_seconds = ?,
                        active_duration_seconds = ?,
                        paused_duration_seconds = ?,
                        questions_attempted = ?,
                        questions_passed = ?,
                        questions_failed = ?,
                        coding_submissions_count = ?,
                        status = 'completed',
                        reflection = COALESCE(?, reflection),
                        notes = COALESCE(?, notes)
                    WHERE id = ?;
                    """,
                    (
                        now_iso,
                        total_duration,
                        req.active_duration_seconds,
                        req.paused_duration_seconds,
                        req.questions_attempted,
                        req.questions_passed,
                        req.questions_failed,
                        req.coding_submissions_count,
                        req.reflection,
                        req.notes,
                        session_id
                    )
                )
            else:
                conn.execute(
                    """
                    UPDATE study_sessions
                    SET ended_at = ?,
                        duration_seconds = ?,
                        questions_attempted = ?,
                        questions_passed = ?,
                        notes = COALESCE(?, notes)
                    WHERE id = ?;
                    """,
                    (
                        now_iso,
                        total_duration,
                        req.questions_attempted,
                        req.questions_passed,
                        req.notes,
                        session_id
                    )
                )
        return self.get_by_id(session_id)

    def abandon_session(self, session_id: str) -> dict[str, Any] | None:
        """Abandons a study session."""
        now_iso = datetime.now(timezone.utc).isoformat()
        with self.db.transaction() as conn:
            if self._has_enhanced_columns(conn):
                conn.execute(
                    "UPDATE study_sessions SET status = 'abandoned', ended_at = ? WHERE id = ?;",
                    (now_iso, session_id)
                )
            else:
                conn.execute(
                    "UPDATE study_sessions SET ended_at = ? WHERE id = ?;",
                    (now_iso, session_id)
                )
        return self.get_by_id(session_id)

    def record_session(self, session: StudySessionCreate) -> dict[str, Any]:
        """Records an already-finished study session (backward compatible)."""
        now = datetime.now(timezone.utc)
        session_id = f"sess_{now.strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:6]}"
        now_iso = now.isoformat()

        active_dur = session.active_duration_seconds or session.duration_seconds

        with self.db.transaction() as conn:
            if self._has_enhanced_columns(conn):
                conn.execute(
                    """
                    INSERT INTO study_sessions (
                        id, subject_id, topic_id, subtopic_id, started_at, ended_at,
                        duration_seconds, active_duration_seconds, paused_duration_seconds,
                        questions_attempted, questions_passed, questions_failed,
                        coding_submissions_count, status, notes, reflection
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        session_id,
                        session.subject_id,
                        session.topic_id,
                        session.subtopic_id,
                        now_iso,
                        now_iso,
                        session.duration_seconds,
                        active_dur,
                        session.paused_duration_seconds,
                        session.questions_attempted,
                        session.questions_passed,
                        session.questions_failed,
                        session.coding_submissions_count,
                        session.status or "completed",
                        session.notes,
                        session.reflection
                    )
                )
            else:
                conn.execute(
                    """
                    INSERT INTO study_sessions (
                        id, subject_id, started_at, ended_at, duration_seconds,
                        questions_attempted, questions_passed, notes
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        session_id,
                        session.subject_id,
                        now_iso,
                        now_iso,
                        session.duration_seconds,
                        session.questions_attempted,
                        session.questions_passed,
                        session.notes
                    )
                )
        return self.get_by_id(session_id)  # type: ignore

    def get_by_id(self, session_id: str) -> dict[str, Any] | None:
        conn = self.db.get_connection()
        cursor = conn.execute("SELECT * FROM study_sessions WHERE id = ?;", (session_id,))
        row = cursor.fetchone()
        return dict(row) if row else None

    def get_active_session(self) -> dict[str, Any] | None:
        """Retrieves the currently ongoing or paused session, if any."""
        conn = self.db.get_connection()
        if self._has_enhanced_columns(conn):
            cur = conn.execute(
                "SELECT * FROM study_sessions WHERE status IN ('active', 'paused') ORDER BY started_at DESC LIMIT 1;"
            )
        else:
            cur = conn.execute(
                "SELECT * FROM study_sessions WHERE ended_at IS NULL ORDER BY started_at DESC LIMIT 1;"
            )
        row = cur.fetchone()
        return dict(row) if row else None

    def get_total_study_hours(self) -> float:
        conn = self.db.get_connection()
        if self._has_enhanced_columns(conn):
            cursor = conn.execute("SELECT SUM(active_duration_seconds) FROM study_sessions WHERE status = 'completed';")
        else:
            cursor = conn.execute("SELECT SUM(duration_seconds) FROM study_sessions;")
        total_sec = cursor.fetchone()[0] or 0
        return round(total_sec / 3600.0, 1)

    def get_total_active_seconds(self) -> int:
        conn = self.db.get_connection()
        if self._has_enhanced_columns(conn):
            cursor = conn.execute("SELECT SUM(active_duration_seconds) FROM study_sessions WHERE status = 'completed';")
        else:
            cursor = conn.execute("SELECT SUM(duration_seconds) FROM study_sessions;")
        val = cursor.fetchone()[0] or 0
        return int(val)

    def get_recent(self, limit: int = 10, subject_id: Optional[str] = None) -> list[dict[str, Any]]:
        conn = self.db.get_connection()
        query = "SELECT * FROM study_sessions"
        params: list[Any] = []
        if subject_id:
            query += " WHERE subject_id = ?"
            params.append(subject_id)
        query += " ORDER BY started_at DESC LIMIT ?;"
        params.append(limit)

        cursor = conn.execute(query, params)
        return [dict(r) for r in cursor.fetchall()]
