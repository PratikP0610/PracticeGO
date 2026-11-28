from datetime import datetime, timezone
from typing import Any
from app.database.connection import Database
from app.models.schemas import SubjectCreate

class SubjectsRepository:
    def __init__(self, db: Database):
        self.db = db

    def get_all(self, term_id: str | None = None) -> list[dict[str, Any]]:
        conn = self.db.get_connection()
        query = "SELECT * FROM subjects"
        params: list[Any] = []
        if term_id:
            query += " WHERE term_id = ?"
            params.append(term_id)
        query += " ORDER BY sort_order ASC;"
        
        cursor = conn.execute(query, params)
        subjects = [dict(row) for row in cursor.fetchall()]

        # Compute dynamic progress metrics for each subject
        for s in subjects:
            self._enrich_subject_stats(conn, s)
        return subjects

    def get_by_id(self, subject_id: str) -> dict[str, Any] | None:
        conn = self.db.get_connection()
        cursor = conn.execute("SELECT * FROM subjects WHERE id = ?;", (subject_id,))
        row = cursor.fetchone()
        if not row:
            return None
        res = dict(row)
        self._enrich_subject_stats(conn, res)
        return res

    def create(self, subject: SubjectCreate) -> dict[str, Any]:
        now_iso = datetime.now(timezone.utc).isoformat()
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO subjects (id, term_id, name, subtitle, accent_color, icon_name, is_coding, sort_order, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    subject.id,
                    subject.term_id,
                    subject.name,
                    subject.subtitle,
                    subject.accent_color,
                    subject.icon_name,
                    1 if subject.is_coding else 0,
                    subject.sort_order,
                    now_iso
                )
            )
        return self.get_by_id(subject.id) # type: ignore

    def _enrich_subject_stats(self, conn: Any, subject: dict[str, Any]) -> None:
        sub_id = subject["id"]
        # Total questions available
        q_cur = conn.execute("SELECT COUNT(*) FROM questions WHERE subject_id = ?;", (sub_id,))
        total_q = q_cur.fetchone()[0]

        # Distinct questions passed
        c_cur = conn.execute(
            """
            SELECT COUNT(DISTINCT question_id) FROM attempts
            WHERE subject_id = ? AND is_correct = 1;
            """,
            (sub_id,)
        )
        completed_q = c_cur.fetchone()[0]

        # Accuracy across all attempts
        att_cur = conn.execute(
            """
            SELECT COUNT(*), SUM(CASE WHEN is_correct = 1 THEN 1 ELSE 0 END)
            FROM attempts WHERE subject_id = ?;
            """,
            (sub_id,)
        )
        total_att, correct_att = att_cur.fetchone()
        accuracy = (correct_att / total_att * 100.0) if total_att and total_att > 0 else 0.0
        progress = (completed_q / total_q * 100.0) if total_q and total_q > 0 else 0.0

        subject["total_questions"] = total_q
        subject["completed_questions"] = completed_q
        subject["progress_percent"] = round(progress, 1)
        subject["accuracy_percent"] = round(accuracy, 1)
        subject["is_coding"] = bool(subject["is_coding"])

