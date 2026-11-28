import json
import uuid
from datetime import datetime, timezone
from typing import Any
from app.database.connection import Database
from app.models.schemas import AttemptCreate

class AttemptsRepository:
    def __init__(self, db: Database):
        self.db = db

    def record_attempt(self, attempt: Any) -> dict[str, Any]:
        """
        Records a user practice attempt in an APPEND-ONLY fashion.
        NEVER updates or overwrites previous attempts.
        Accepts either an AttemptCreate model or a raw dictionary.
        """
        now = datetime.now(timezone.utc)
        attempt_id = f"att_{now.strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:6]}"
        iso_timestamp = now.isoformat()

        if isinstance(attempt, dict):
            test_results = attempt.get("test_results") or []
            question_id = attempt["question_id"]
            subject_id = attempt["subject_id"]
            attempt_type = attempt.get("attempt_type", "coding")
            submitted_code = attempt.get("submitted_code")
            selected_option_id = attempt.get("selected_option_id")
            is_correct = bool(attempt.get("is_correct", False))
            score_percent = float(attempt.get("score_percent", 0.0))
            passed_test_cases = int(attempt.get("passed_test_cases", 0))
            total_test_cases = int(attempt.get("total_test_cases", 0))
            runtime_ms = attempt.get("runtime_ms")
            memory_mb = attempt.get("memory_mb")
            error_message = attempt.get("error_message")
            attempted_at = attempt.get("attempted_at") or iso_timestamp
        else:
            test_results = attempt.test_results or []
            question_id = attempt.question_id
            subject_id = attempt.subject_id
            attempt_type = attempt.attempt_type
            submitted_code = attempt.submitted_code
            selected_option_id = attempt.selected_option_id
            is_correct = attempt.is_correct
            score_percent = attempt.score_percent
            passed_test_cases = attempt.passed_test_cases
            total_test_cases = attempt.total_test_cases
            runtime_ms = attempt.runtime_ms
            memory_mb = attempt.memory_mb
            error_message = attempt.error_message
            attempted_at = iso_timestamp

        test_results_json = json.dumps(test_results)

        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO attempts (
                    id, question_id, subject_id, attempt_type, submitted_code,
                    selected_option_id, is_correct, score_percent, passed_test_cases,
                    total_test_cases, test_results, runtime_ms, memory_mb,
                    error_message, attempted_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    attempt_id,
                    question_id,
                    subject_id,
                    attempt_type,
                    submitted_code,
                    selected_option_id,
                    1 if is_correct else 0,
                    score_percent,
                    passed_test_cases,
                    total_test_cases,
                    test_results_json,
                    runtime_ms,
                    memory_mb,
                    error_message,
                    attempted_at
                )
            )

            # If attempt was incorrect, enqueue for academic revision
            if not is_correct:
                rev_id = f"rev_{uuid.uuid4().hex[:8]}"
                cur = conn.execute("PRAGMA table_info(revision_queue);")
                rev_cols = {r[1] for r in cur.fetchall()}
                if "explanation" in rev_cols:
                    conn.execute(
                        """
                        INSERT INTO revision_queue (id, question_id, subject_id, priority, reason, added_at, is_resolved, interval_days, review_count, status, explanation)
                        VALUES (?, ?, ?, 1, 'failed_attempt', ?, 0, 1, 0, 'pending', 'Automatic queue after incorrect attempt.');
                        """,
                        (rev_id, question_id, subject_id, iso_timestamp)
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO revision_queue (id, question_id, subject_id, priority, reason, added_at, is_resolved)
                        VALUES (?, ?, ?, 1, 'failed_attempt', ?, 0);
                        """,
                        (rev_id, question_id, subject_id, iso_timestamp)
                    )

            # Increment daily target count for today
            today_str = now.strftime("%Y-%m-%d")
            conn.execute(
                """
                UPDATE daily_targets
                SET completed_count = completed_count + 1
                WHERE target_date = ?;
                """,
                (today_str,)
            )

        return self.get_by_id(attempt_id) # type: ignore

    def get_by_id(self, attempt_id: str) -> dict[str, Any] | None:
        conn = self.db.get_connection()
        cursor = conn.execute("SELECT * FROM attempts WHERE id = ?;", (attempt_id,))
        row = cursor.fetchone()
        if not row:
            return None
        res = dict(row)
        res["is_correct"] = bool(res["is_correct"])
        if res.get("test_results") and isinstance(res["test_results"], str):
            try:
                res["test_results"] = json.loads(res["test_results"])
            except Exception:
                res["test_results"] = []
        return res

    def get_by_question(self, question_id: str) -> list[dict[str, Any]]:
        conn = self.db.get_connection()
        cursor = conn.execute(
            "SELECT * FROM attempts WHERE question_id = ? ORDER BY attempted_at DESC;",
            (question_id,)
        )
        attempts = []
        for row in cursor.fetchall():
            item = dict(row)
            item["is_correct"] = bool(item["is_correct"])
            if item.get("test_results") and isinstance(item["test_results"], str):
                try:
                    item["test_results"] = json.loads(item["test_results"])
                except Exception:
                    item["test_results"] = []
            attempts.append(item)
        return attempts

    def get_recent(self, limit: int = 10) -> list[dict[str, Any]]:
        conn = self.db.get_connection()
        cursor = conn.execute(
            """
            SELECT a.*, q.title as question_title, s.name as subject_name
            FROM attempts a
            LEFT JOIN questions q ON a.question_id = q.id
            LEFT JOIN subjects s ON a.subject_id = s.id
            ORDER BY a.attempted_at DESC
            LIMIT ?;
            """,
            (limit,)
        )
        recent = []
        for row in cursor.fetchall():
            item = dict(row)
            item["is_correct"] = bool(item["is_correct"])
            if item.get("test_results") and isinstance(item["test_results"], str):
                try:
                    item["test_results"] = json.loads(item["test_results"])
                except Exception:
                    item["test_results"] = []
            recent.append(item)
        return recent

    def get_aggregate_stats(self) -> dict[str, Any]:
        conn = self.db.get_connection()
        cursor = conn.execute(
            """
            SELECT 
                COUNT(*) as total_attempts,
                COUNT(DISTINCT question_id) as distinct_questions,
                SUM(CASE WHEN is_correct = 1 THEN 1 ELSE 0 END) as correct_attempts,
                COUNT(DISTINCT CASE WHEN is_correct = 1 THEN question_id ELSE NULL END) as solved_questions
            FROM attempts;
            """
        )
        row = cursor.fetchone()
        total_att = row["total_attempts"] or 0
        correct_att = row["correct_attempts"] or 0
        solved_q = row["solved_questions"] or 0
        accuracy = (correct_att / total_att * 100.0) if total_att > 0 else 0.0

        return {
            "total_attempts": total_att,
            "solved_questions": solved_q,
            "accuracy_percent": round(accuracy, 1)
        }

