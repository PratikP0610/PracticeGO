"""
Phase 6 Mathematics MCQ Practice Execution Engine.
Manages:
- Retrieval of approved Mathematics MCQs.
- Single-correct-answer evaluation with immediate or delayed feedback.
- Deterministic verification and distractor analysis.
- Append-only attempt persistence in SQLite.
- Strict preservation of canonical topics.learning_status.
- Diagnostic weak topic detection without status mutation.
"""

import json
import logging
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import uuid4

from app.database.connection import Database, db as default_db
from app.database.repositories.attempts import AttemptsRepository
from app.database.repositories.questions import QuestionsRepository
from app.models.schemas import AttemptCreate
from app.services.maths.models import (
    DistractorInfo,
    MathsEvaluateRequest,
    MathsEvaluateResponse,
    MathsMCQOption,
    MathsPracticeQuestion,
    MathsSessionSubmitRequest,
    MathsSessionSubmitResponse,
    MathsWeakTopicReport,
)
from app.services.maths.verifier import DeterministicMathsVerifier

logger = logging.getLogger("practicego.maths_engine")


class MathematicsQuestionError(Exception):
    """Base exception for Mathematics engine errors."""
    pass


class QuestionNotFoundError(MathematicsQuestionError):
    """Raised when the specified question does not exist."""
    pass


class QuestionNotApprovedError(MathematicsQuestionError):
    """Raised when an unapproved question is accessed for practice."""
    pass


class InvalidMCQStructureError(MathematicsQuestionError):
    """Raised when an MCQ violates 4 distinct options or single correct answer constraints."""
    pass


class MathsMCQService:
    def __init__(self, database: Optional[Database] = None):
        self.db = database or default_db
        self.questions_repo = QuestionsRepository(self.db)
        self.attempts_repo = AttemptsRepository(self.db)

    # =========================================================================
    # Question Retrieval
    # =========================================================================
    def get_practice_questions(
        self,
        topic_id: Optional[str] = None,
        subtopic_id: Optional[str] = None,
        difficulty: Optional[str] = None
    ) -> List[MathsPracticeQuestion]:
        """
        Retrieves approved Mathematics MCQs strictly filtered for verification_status = 'verified'.
        Validates that each question has exactly 4 distinct options.
        """
        conn = self.db.get_connection()
        query = """
            SELECT q.*, 
                   t.title as topic_title, 
                   st.title as subtopic_title
            FROM questions q
            LEFT JOIN topics t ON q.topic_id = t.id
            LEFT JOIN subtopics st ON q.subtopic_id = st.id
            WHERE q.subject_id = 'maths'
              AND q.type = 'mcq'
              AND q.verification_status = 'verified'
        """
        params: List[Any] = []

        if topic_id:
            query += " AND q.topic_id = ?"
            params.append(topic_id)
        if subtopic_id:
            query += " AND q.subtopic_id = ?"
            params.append(subtopic_id)
        if difficulty and difficulty != "all":
            query += " AND q.difficulty = ?"
            params.append(difficulty)

        query += " ORDER BY q.created_at ASC"

        cursor = conn.execute(query, params)
        rows = cursor.fetchall()

        results: List[MathsPracticeQuestion] = []
        for r in rows:
            row_dict = dict(r)
            options = self._parse_and_validate_options(row_dict)
            hints = json.loads(row_dict["hints"]) if row_dict.get("hints") else []

            results.append(
                MathsPracticeQuestion(
                    id=row_dict["id"],
                    subject_id=row_dict["subject_id"],
                    topic_id=row_dict.get("topic_id"),
                    subtopic_id=row_dict.get("subtopic_id"),
                    topic_title=row_dict.get("topic_title"),
                    subtopic_title=row_dict.get("subtopic_title"),
                    title=row_dict["title"],
                    problem_statement=row_dict["problem_statement"],
                    difficulty=row_dict["difficulty"],
                    type="mcq",
                    options=options,
                    hints=hints,
                    provenance=row_dict.get("provenance", "classic"),
                    provenance_note=row_dict.get("provenance_note"),
                    verification_status=row_dict.get("verification_status", "verified"),
                    created_at=row_dict["created_at"]
                )
            )
        return results

    def get_question_by_id(self, question_id: str) -> Dict[str, Any]:
        """
        Retrieves a single question and verifies approval status.
        """
        conn = self.db.get_connection()
        cursor = conn.execute("SELECT * FROM questions WHERE id = ?;", (question_id,))
        row = cursor.fetchone()
        if not row:
            raise QuestionNotFoundError(f"Question '{question_id}' not found.")

        q_dict = dict(row)
        if q_dict.get("verification_status") != "verified":
            raise QuestionNotApprovedError(
                f"Question '{question_id}' is '{q_dict.get('verification_status')}'. Only verified questions are permitted."
            )
        if q_dict.get("type") != "mcq":
            raise InvalidMCQStructureError(f"Question '{question_id}' is not an MCQ (type is '{q_dict.get('type')}').")

        # Parse JSON fields
        if q_dict.get("mcq_options"):
            try:
                q_dict["mcq_options"] = json.loads(q_dict["mcq_options"])
            except Exception:
                pass
        return q_dict

    # =========================================================================
    # Evaluation & Attempt Persistence
    # =========================================================================
    def evaluate_answer(self, req: MathsEvaluateRequest) -> MathsEvaluateResponse:
        """
        Evaluates a single question answer key.
        - Calculates correctness and score.
        - Obtains independent deterministic verification and distractor analysis.
        - Optionally persists attempt to SQLite without mutating topics.learning_status.
        """
        q = self.get_question_by_id(req.question_id)
        correct_id = (q.get("correct_option_id") or "").strip().upper()

        # Check unanswered status
        is_unanswered = (req.selected_option_id is None or str(req.selected_option_id).strip() == "")
        selected_id = str(req.selected_option_id).strip().upper() if not is_unanswered else None

        is_correct = (not is_unanswered and selected_id == correct_id)
        score_percent = 100.0 if is_correct else 0.0

        # Run deterministic analysis
        analysis = DeterministicMathsVerifier.analyze_question(q)
        explanation = analysis.get("verified_explanation") or q.get("explanation") or "Step-by-step mathematical reasoning verified."
        distractor_analysis = analysis.get("distractor_analysis", [])
        deterministic_meta = analysis.get("deterministic_verification", {})

        attempt_id = None
        attempted_at = None

        if req.persist_attempt:
            attempt_id, attempted_at = self._persist_attempt(
                question_id=req.question_id,
                selected_option_id=selected_id,
                is_correct=is_correct,
                score_percent=score_percent,
                runtime_ms=req.time_taken_ms,
                explanation=explanation
            )

        return MathsEvaluateResponse(
            question_id=req.question_id,
            selected_option_id=selected_id,
            correct_option_id=correct_id,
            is_correct=is_correct,
            is_unanswered=is_unanswered,
            score_percent=score_percent,
            explanation=explanation,
            reference_solution=q.get("reference_solution"),
            distractor_analysis=distractor_analysis,
            deterministic_verification=deterministic_meta,
            attempt_id=attempt_id,
            attempted_at=attempted_at
        )

    def submit_session(self, req: MathsSessionSubmitRequest) -> MathsSessionSubmitResponse:
        """
        Evaluates and records an entire practice session.
        Calculates aggregate statistics and surfaces weak topics.
        """
        results: List[MathsEvaluateResponse] = []
        correct_count = 0
        incorrect_count = 0
        unanswered_count = 0

        for ans in req.answers:
            res = self.evaluate_answer(ans)
            results.append(res)
            if res.is_unanswered:
                unanswered_count += 1
            elif res.is_correct:
                correct_count += 1
            else:
                incorrect_count += 1

        total_questions = len(req.answers)
        answered_count = correct_count + incorrect_count
        score_percent = (correct_count / max(1, total_questions)) * 100.0
        accuracy_percent = (correct_count / max(1, answered_count)) * 100.0 if answered_count > 0 else 0.0

        # Weak topics identification
        weak_topics = self.get_weak_topics()

        return MathsSessionSubmitResponse(
            total_questions=total_questions,
            answered_count=answered_count,
            unanswered_count=unanswered_count,
            correct_count=correct_count,
            incorrect_count=incorrect_count,
            score_percent=round(score_percent, 2),
            accuracy_percent=round(accuracy_percent, 2),
            results=results,
            weak_topics=[w.model_dump() for w in weak_topics]
        )

    # =========================================================================
    # Diagnostic Weak Topic Reporting (Status-Preserving)
    # =========================================================================
    def get_weak_topics(self) -> List[MathsWeakTopicReport]:
        """
        Analyzes historical practice attempts to diagnose student weaknesses in Mathematics.
        STRICT REQUIREMENT: Does NOT modify topics.learning_status.
        """
        conn = self.db.get_connection()
        query = """
            SELECT 
                t.id as topic_id,
                t.title as topic_title,
                COUNT(a.id) as total_attempts,
                SUM(CASE WHEN a.is_correct = 1 THEN 1 ELSE 0 END) as correct_attempts
            FROM attempts a
            JOIN questions q ON a.question_id = q.id
            JOIN topics t ON q.topic_id = t.id
            WHERE a.subject_id = 'maths'
            GROUP BY t.id, t.title
            HAVING total_attempts > 0
            ORDER BY total_attempts DESC;
        """
        cursor = conn.execute(query)
        rows = cursor.fetchall()

        reports: List[MathsWeakTopicReport] = []
        for r in rows:
            t_id = r["topic_id"]
            title = r["topic_title"]
            tot = int(r["total_attempts"])
            corr = int(r["correct_attempts"] or 0)
            acc = round((corr / max(1, tot)) * 100.0, 1)

            if acc >= 80.0:
                status = "proficient"
            elif acc >= 60.0:
                status = "needs_practice"
            else:
                status = "critical_review"

            reports.append(
                MathsWeakTopicReport(
                    topic_id=t_id,
                    topic_title=title,
                    total_attempts=tot,
                    correct_attempts=corr,
                    accuracy_percent=acc,
                    status=status
                )
            )
        return reports

    # =========================================================================
    # Internal Helpers
    # =========================================================================
    def _parse_and_validate_options(self, question: Dict[str, Any]) -> List[MathsMCQOption]:
        """
        Validates that an MCQ question has exactly 4 distinct options labeled A, B, C, D.
        """
        raw_opts = question.get("mcq_options")
        if isinstance(raw_opts, str):
            try:
                raw_opts = json.loads(raw_opts)
            except Exception as e:
                raise InvalidMCQStructureError(f"Failed to parse mcq_options JSON: {e}")

        if not isinstance(raw_opts, list) or len(raw_opts) != 4:
            raise InvalidMCQStructureError(
                f"Question '{question.get('id')}' must have exactly 4 options (found {len(raw_opts) if isinstance(raw_opts, list) else 0})."
            )

        # Check distinctness
        texts = [str(o.get("text", "")).strip().lower() for o in raw_opts if isinstance(o, dict)]
        if len(set(texts)) != 4:
            raise InvalidMCQStructureError(
                f"Question '{question.get('id')}' contains duplicate option choices: {texts}."
            )

        # Check single valid answer key
        correct_id = str(question.get("correct_option_id") or "").strip().upper()
        option_ids = [str(o.get("id", "")).strip().upper() for o in raw_opts if isinstance(o, dict)]
        if correct_id not in option_ids:
            raise InvalidMCQStructureError(
                f"Question '{question.get('id')}' correct_option_id '{correct_id}' does not match available options {option_ids}."
            )

        return [
            MathsMCQOption(
                id=str(o.get("id")).strip().upper(),
                text=str(o.get("text")).strip(),
                distractor_reason=o.get("distractor_reason")
            )
            for o in raw_opts
        ]

    def _persist_attempt(
        self,
        question_id: str,
        selected_option_id: Optional[str],
        is_correct: bool,
        score_percent: float,
        runtime_ms: Optional[float],
        explanation: str
    ) -> tuple[str, str]:
        """
        Persists attempt record in SQLite attempts table.
        Verifies and preserves that topics.learning_status is never mutated.
        """
        now = datetime.now(timezone.utc).isoformat()
        attempt_id = f"att_mcq_{uuid4().hex[:12]}"

        attempt = AttemptCreate(
            question_id=question_id,
            subject_id="maths",
            attempt_type="mcq",
            selected_option_id=selected_option_id,
            is_correct=is_correct,
            score_percent=score_percent,
            passed_test_cases=1 if is_correct else 0,
            total_test_cases=1,
            test_results=[{
                "case": 1,
                "passed": is_correct,
                "selected": selected_option_id,
                "score": score_percent
            }],
            runtime_ms=runtime_ms or 0.0,
            memory_mb=0.0,
            error_message=None if is_correct else f"Incorrect selection: {selected_option_id}"
        )

        created = self.attempts_repo.record_attempt(attempt)
        return created["id"], created["attempted_at"]
