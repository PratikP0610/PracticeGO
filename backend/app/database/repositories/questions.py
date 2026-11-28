import json
from datetime import datetime, timezone
from typing import Any
from app.database.connection import Database
from app.models.schemas import QuestionBankCreate, QuestionCreate

class QuestionsRepository:
    def __init__(self, db: Database):
        self.db = db

    # =========================================================================
    # Question Banks
    # =========================================================================
    def get_banks(self, subject_id: str | None = None) -> list[dict[str, Any]]:
        conn = self.db.get_connection()
        query = "SELECT * FROM question_banks"
        params: list[Any] = []
        if subject_id:
            query += " WHERE subject_id = ?"
            params.append(subject_id)
        query += " ORDER BY created_at DESC;"
        
        cursor = conn.execute(query, params)
        banks = [dict(row) for row in cursor.fetchall()]

        # Dynamic live question counts per bank
        for b in banks:
            count_cur = conn.execute("SELECT COUNT(*) FROM questions WHERE question_bank_id = ?;", (b["id"],))
            b["question_count"] = count_cur.fetchone()[0]
        return banks

    def create_bank(self, bank: QuestionBankCreate) -> dict[str, Any]:
        now_iso = datetime.now(timezone.utc).isoformat()
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO question_banks (id, subject_id, topic_id, title, difficulty, provenance, question_count, completion_percent, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 0, 0.0, ?);
                """,
                (bank.id, bank.subject_id, bank.topic_id, bank.title, bank.difficulty, bank.provenance, now_iso)
            )
        conn = self.db.get_connection()
        row = conn.execute("SELECT * FROM question_banks WHERE id = ?;", (bank.id,)).fetchone()
        return dict(row)

    # =========================================================================
    # Individual Questions
    # =========================================================================
    def get_questions(
        self,
        subject_id: str | None = None,
        question_bank_id: str | None = None,
        topic_id: str | None = None,
        difficulty: str | None = None,
        verification_status: str | None = None,
        limit: int = 50,
        offset: int = 0
    ) -> list[dict[str, Any]]:
        conn = self.db.get_connection()
        filters = []
        params: list[Any] = []

        if subject_id:
            filters.append("subject_id = ?")
            params.append(subject_id)
        if question_bank_id:
            filters.append("question_bank_id = ?")
            params.append(question_bank_id)
        if topic_id:
            filters.append("topic_id = ?")
            params.append(topic_id)
        if difficulty:
            filters.append("difficulty = ?")
            params.append(difficulty)
        if verification_status:
            filters.append("verification_status = ?")
            params.append(verification_status)

        query = "SELECT * FROM questions"
        if filters:
            query += " WHERE " + " AND ".join(filters)
        query += " ORDER BY created_at DESC LIMIT ? OFFSET ?;"
        params.extend([limit, offset])

        cursor = conn.execute(query, params)
        questions = [dict(row) for row in cursor.fetchall()]

        for q in questions:
            self._unpack_json_fields(q)
            # Fetch test cases
            tc_cursor = conn.execute(
                "SELECT * FROM test_cases WHERE question_id = ? ORDER BY sort_order ASC;",
                (q["id"],)
            )
            q["test_cases"] = [dict(r) for r in tc_cursor.fetchall()]
        return questions

    def get_by_id(self, question_id: str) -> dict[str, Any] | None:
        conn = self.db.get_connection()
        cursor = conn.execute("SELECT * FROM questions WHERE id = ?;", (question_id,))
        row = cursor.fetchone()
        if not row:
            return None
        q = dict(row)
        self._unpack_json_fields(q)
        tc_cursor = conn.execute(
            "SELECT * FROM test_cases WHERE question_id = ? ORDER BY sort_order ASC;",
            (q["id"],)
        )
        q["test_cases"] = [dict(r) for r in tc_cursor.fetchall()]
        return q

    def create_question(self, q: QuestionCreate) -> dict[str, Any]:
        now_iso = datetime.now(timezone.utc).isoformat()
        hints_json = json.dumps(q.hints)
        mcq_json = json.dumps(q.mcq_options)
        examples_json = json.dumps(q.examples)
        constraints_json = json.dumps(q.constraints)

        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO questions (
                    id, question_bank_id, subject_id, topic_id, subtopic_id, title,
                    problem_statement, type, difficulty, starter_code, reference_solution,
                    time_complexity, space_complexity, hints, explanation, correct_option_id,
                    mcq_options, examples, constraints, provenance, provenance_note, verification_status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    q.id, q.question_bank_id, q.subject_id, q.topic_id, q.subtopic_id,
                    q.title, q.problem_statement, q.type, q.difficulty, q.starter_code,
                    q.reference_solution, q.time_complexity, q.space_complexity, hints_json,
                    q.explanation, q.correct_option_id, mcq_json, examples_json,
                    constraints_json, q.provenance, q.provenance_note, q.verification_status, now_iso
                )
            )

            # Insert test cases
            for idx, tc in enumerate(q.test_cases):
                tc_id = f"tc-{q.id}-{idx+1}"
                conn.execute(
                    """
                    INSERT INTO test_cases (id, question_id, input, expected_output, is_hidden, sort_order)
                    VALUES (?, ?, ?, ?, ?, ?);
                    """,
                    (tc_id, q.id, tc.input, tc.expected_output, 1 if tc.is_hidden else 0, tc.sort_order or idx+1)
                )

            # Update bank count if linked
            if q.question_bank_id:
                conn.execute(
                    """
                    UPDATE question_banks
                    SET question_count = (SELECT COUNT(*) FROM questions WHERE question_bank_id = ?)
                    WHERE id = ?;
                    """,
                    (q.question_bank_id, q.question_bank_id)
                )

        return self.get_by_id(q.id) # type: ignore

    def _unpack_json_fields(self, q: dict[str, Any]) -> None:
        for field in ("hints", "mcq_options", "examples", "constraints"):
            raw = q.get(field)
            if raw and isinstance(raw, str):
                try:
                    q[field] = json.loads(raw)
                except Exception:
                    q[field] = []
            elif raw is None:
                q[field] = []

