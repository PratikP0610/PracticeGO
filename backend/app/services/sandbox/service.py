"""
High-Level Code Execution and Practice Service for PracticeGO.
Integrates:
- Approved question loading from the Phase 4 question bank.
- Isolated compilation and execution via JavaExecutor and JavaScriptExecutor.
- Test-case evaluation via TestEvaluator.
- Immutable attempt persistence via AttemptsRepository without mutating canonical learning statuses.
"""

import json
import logging
from typing import Any, Dict, List, Optional

from app.database.connection import Database, db as default_db
from app.database.repositories.attempts import AttemptsRepository
from app.database.repositories.questions import QuestionsRepository
from app.models.schemas import AttemptCreate
from app.services.sandbox.evaluator import TestEvaluator
from app.services.sandbox.java_executor import JavaExecutor
from app.services.sandbox.javascript_executor import JavaScriptExecutor
from app.services.sandbox.models import (
    EvaluationReport,
    PracticeExecutionRequest,
    PracticeSubmissionRequest,
    PracticeSubmissionResponse,
)

logger = logging.getLogger("practicego.execution_service")


class QuestionNotApprovedError(Exception):
    """Raised when an unapproved question is requested for practice."""
    pass


class UnsupportedLanguageError(Exception):
    """Raised when an unsupported language is requested."""
    pass


class CodeExecutionService:
    def __init__(self, database: Optional[Database] = None):
        self.db = database or default_db
        self.questions_repo = QuestionsRepository(self.db)
        self.attempts_repo = AttemptsRepository(self.db)

    # =========================================================================
    # Question Retrieval for Coding Workspaces
    # =========================================================================
    def get_practice_questions(
        self,
        subject_id: str,
        topic_id: Optional[str] = None,
        difficulty: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """
        Retrieves approved coding questions for practice.
        STRICT REQUIREMENT: Excludes pending_review and flagged (rejected) questions.
        Masks inputs and expected outputs of hidden test cases.
        """
        conn = self.db.get_connection()
        query = """
            SELECT * FROM questions
            WHERE subject_id = ?
              AND type IN ('coding', 'debugging', 'tracing')
              AND verification_status = 'verified'
        """
        params: List[Any] = [subject_id]

        if topic_id:
            query += " AND topic_id = ?"
            params.append(topic_id)
        if difficulty:
            query += " AND difficulty = ?"
            params.append(difficulty)

        query += " ORDER BY created_at DESC;"
        rows = conn.execute(query, params).fetchall()

        questions: List[Dict[str, Any]] = []
        for r in rows:
            q = dict(r)
            self.questions_repo._unpack_json_fields(q)

            # Retrieve test cases and mask hidden ones
            tc_cursor = conn.execute(
                "SELECT * FROM test_cases WHERE question_id = ? ORDER BY sort_order ASC;",
                (q["id"],)
            )
            raw_cases = [dict(c) for c in tc_cursor.fetchall()]
            q["test_cases"] = [self._mask_test_case_for_client(c) for c in raw_cases]
            q["total_test_cases"] = len(raw_cases)
            q["hidden_test_cases_count"] = sum(1 for c in raw_cases if c.get("is_hidden"))
            questions.append(q)

        return questions

    def get_practice_question_by_id(self, question_id: str) -> Dict[str, Any]:
        """
        Retrieves a single question for practice with masked hidden test cases.
        """
        conn = self.db.get_connection()
        row = conn.execute("SELECT * FROM questions WHERE id = ?;", (question_id,)).fetchone()
        if not row:
            raise KeyError(f"Question '{question_id}' not found.")

        q = dict(row)
        if q.get("verification_status") != "verified":
            raise QuestionNotApprovedError(
                f"Question '{question_id}' has verification status '{q.get('verification_status')}'. Only approved questions are accessible in practice sessions."
            )

        self.questions_repo._unpack_json_fields(q)
        tc_cursor = conn.execute(
            "SELECT * FROM test_cases WHERE question_id = ? ORDER BY sort_order ASC;",
            (question_id,)
        )
        raw_cases = [dict(c) for c in tc_cursor.fetchall()]
        q["test_cases"] = [self._mask_test_case_for_client(c) for c in raw_cases]
        q["total_test_cases"] = len(raw_cases)
        q["hidden_test_cases_count"] = sum(1 for c in raw_cases if c.get("is_hidden"))
        return q

    # =========================================================================
    # Test Run Execution (Does NOT persist attempt)
    # =========================================================================
    def execute_test_run(self, req: PracticeExecutionRequest) -> EvaluationReport:
        """
        Executes student code against visible test cases and custom test cases.
        Does not record an attempt in the database.
        """
        raw_q = self._get_raw_question_and_cases(req.question_id)

        # Filter to visible test cases
        visible_cases = [tc for tc in raw_q["test_cases"] if not tc.get("is_hidden")]

        # Append custom test cases if provided
        if req.custom_inputs:
            for c_idx, c_in in enumerate(req.custom_inputs):
                visible_cases.append({
                    "id": f"custom-{c_idx+1}",
                    "input": c_in,
                    "expected_output": "",
                    "is_hidden": False,
                    "is_custom": True
                })

        test_inputs = [str(tc.get("input", "")) for tc in visible_cases]

        # Execute in sandbox
        if req.language == "java":
            comp_err, run_results = JavaExecutor.execute_java_solution(req.code, test_inputs)
        elif req.language == "javascript":
            comp_err, run_results = JavaScriptExecutor.execute_javascript_solution(req.code, test_inputs)
        else:
            raise UnsupportedLanguageError(f"Unsupported practice language '{req.language}'. Must be 'java' or 'javascript'.")

        return TestEvaluator.evaluate_results(
            test_case_specs=visible_cases,
            run_results=run_results,
            compilation_error=comp_err
        )

    # =========================================================================
    # Official Submission (Evaluates ALL cases & persists attempt)
    # =========================================================================
    def submit_solution(self, req: PracticeSubmissionRequest) -> PracticeSubmissionResponse:
        """
        Executes student code against ALL test cases (visible and hidden),
        evaluates final score, and atomically persists the attempt to SQLite.
        STRICT INVARIANT: Preserves topics.learning_status completely unmutated.
        """
        raw_q = self._get_raw_question_and_cases(req.question_id)
        all_cases = raw_q["test_cases"]
        test_inputs = [str(tc.get("input", "")) for tc in all_cases]

        # Execute in sandbox
        if req.language == "java":
            comp_err, run_results = JavaExecutor.execute_java_solution(req.code, test_inputs)
        elif req.language == "javascript":
            comp_err, run_results = JavaScriptExecutor.execute_javascript_solution(req.code, test_inputs)
        else:
            raise UnsupportedLanguageError(f"Unsupported practice language '{req.language}'.")

        report = TestEvaluator.evaluate_results(
            test_case_specs=all_cases,
            run_results=run_results,
            compilation_error=comp_err
        )

        # Prepare attempt record
        error_msg = report.compilation_error or report.runtime_error
        serialized_results = [r.model_dump() for r in report.test_results]

        attempt_create = AttemptCreate(
            question_id=req.question_id,
            subject_id=raw_q["subject_id"],
            attempt_type="coding",
            submitted_code=req.code,
            is_correct=report.is_correct,
            score_percent=report.score_percent,
            passed_test_cases=report.passed_count,
            total_test_cases=report.total_count,
            test_results=serialized_results,
            runtime_ms=float(report.total_runtime_ms),
            memory_mb=float(report.peak_memory_mb),
            error_message=error_msg
        )

        persisted = self.attempts_repo.record_attempt(attempt_create)

        return PracticeSubmissionResponse(
            attempt_id=persisted["id"],
            question_id=req.question_id,
            subject_id=raw_q["subject_id"],
            is_correct=report.is_correct,
            score_percent=report.score_percent,
            passed_test_cases=report.passed_count,
            total_test_cases=report.total_count,
            status=report.status,
            total_runtime_ms=report.total_runtime_ms,
            peak_memory_mb=report.peak_memory_mb,
            test_results=report.test_results,
            compilation_error=report.compilation_error,
            error_message=error_msg,
            attempted_at=persisted["attempted_at"]
        )

    # =========================================================================
    # Helpers
    # =========================================================================
    def _get_raw_question_and_cases(self, question_id: str) -> Dict[str, Any]:
        conn = self.db.get_connection()
        row = conn.execute("SELECT * FROM questions WHERE id = ?;", (question_id,)).fetchone()
        if not row:
            raise KeyError(f"Question '{question_id}' not found.")

        q = dict(row)
        tc_cursor = conn.execute(
            "SELECT * FROM test_cases WHERE question_id = ? ORDER BY sort_order ASC;",
            (question_id,)
        )
        q["test_cases"] = [dict(r) for r in tc_cursor.fetchall()]
        return q

    def _mask_test_case_for_client(self, tc: Dict[str, Any]) -> Dict[str, Any]:
        copy_tc = dict(tc)
        if copy_tc.get("is_hidden"):
            copy_tc["input"] = "[Hidden Test Case]"
            copy_tc["expected_output"] = "[Hidden Expected Output]"
        return copy_tc

