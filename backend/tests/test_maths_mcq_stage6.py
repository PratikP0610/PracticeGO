"""
Comprehensive Test Suite for Phase 6 Mathematics MCQ Engine.
Tests:
- Exactly 4 options constraint.
- Single correct answer key constraint.
- Duplicate options rejection.
- Invalid answer keys rejection.
- Missing explanations rejection.
- Mathematical evaluation (correct, incorrect, unanswered).
- Topic and subtopic provenance preservation.
- Attempt persistence in SQLite.
- Canonical topics.learning_status preservation.
- Deterministic verification engine and distractor analysis.
- Practice session batch evaluation and weak topic aggregation.
- Exclusion of unapproved / pending questions.
"""

import json
from datetime import datetime, timezone
import pytest
from fastapi.testclient import TestClient

from app.database.connection import Database
from app.models.schemas import QuestionCreate, TopicCreate
from app.services.maths.engine import (
    InvalidMCQStructureError,
    MathsMCQService,
    QuestionNotApprovedError,
    QuestionNotFoundError,
)
from app.services.maths.models import (
    MathsEvaluateRequest,
    MathsSessionSubmitRequest,
)
from app.services.maths.verifier import DeterministicMathsVerifier
from app.services.question_validator import question_validator


# =============================================================================
# Helper Utilities
# =============================================================================
def seed_maths_topic(db: Database, topic_id: str, title: str, status: str = "not_started") -> str:
    conn = db.get_connection()
    conn.execute(
        "INSERT OR IGNORE INTO subjects (id, term_id, name, subtitle, accent_color, icon_name, is_coding, sort_order, created_at) "
        "VALUES ('maths', 'term-1-fall-2026', 'MATHEMATICS', 'MCQ Practice', '#42BD86', 'Sigma', 0, 3, '2026-11-03T00:00:00Z');"
    )
    conn.execute(
        "INSERT INTO topics (id, subject_id, title, description, learning_status, sort_order, created_at) "
        "VALUES (?, 'maths', ?, 'Test Topic', ?, 1, '2026-11-03T00:00:00Z');",
        (topic_id, title, status)
    )
    conn.commit()
    return topic_id


def seed_maths_question(
    db: Database,
    q_id: str,
    topic_id: str | None,
    title: str,
    problem_statement: str,
    options: list[dict[str, str]],
    correct_id: str,
    explanation: str,
    difficulty: str = "intermediate",
    verification_status: str = "verified",
    provenance: str = "classic",
    provenance_note: str | None = None
) -> str:
    conn = db.get_connection()
    conn.execute(
        "INSERT INTO questions ("
        "   id, question_bank_id, subject_id, topic_id, subtopic_id, title, problem_statement, "
        "   type, difficulty, starter_code, reference_solution, hints, explanation, correct_option_id, "
        "   mcq_options, examples, constraints, provenance, provenance_note, verification_status, created_at"
        ") VALUES (?, 'bank-3', 'maths', ?, NULL, ?, ?, 'mcq', ?, NULL, NULL, '[]', ?, ?, ?, '[]', '[]', ?, ?, ?, ?);",
        (
            q_id,
            topic_id,
            title,
            problem_statement,
            difficulty,
            explanation,
            correct_id,
            json.dumps(options),
            provenance,
            provenance_note,
            verification_status,
            datetime.now(timezone.utc).isoformat()
        )
    )
    conn.commit()
    return q_id


# =============================================================================
# 1. Structural MCQ Constraints (4 Options, Single Key, Distinctness)
# =============================================================================
def test_maths_mcq_requires_exactly_four_options(temp_db: Database):
    """Verifies that an MCQ with fewer or more than 4 options is strictly rejected."""
    topic_id = seed_maths_topic(temp_db, "top-maths-opt-test", "Algebra")

    # 3 options (too few)
    bad_options_3 = [
        {"id": "A", "text": "11"},
        {"id": "B", "text": "13"},
        {"id": "C", "text": "15"}
    ]
    q_id_3 = seed_maths_question(
        temp_db, "q-bad-3", topic_id, "Bad 3 Options", "Solve x^2 - 5x + 6 = 0",
        bad_options_3, "B", "Valid step-by-step explanation."
    )

    svc = MathsMCQService(database=temp_db)
    with pytest.raises(InvalidMCQStructureError, match="must have exactly 4 options"):
        svc.get_practice_questions(topic_id=topic_id)


def test_maths_mcq_rejects_duplicate_options(temp_db: Database):
    """Verifies that MCQs with duplicate option text choices are strictly rejected."""
    topic_id = seed_maths_topic(temp_db, "top-maths-dup-opt", "Functions")

    duplicate_options = [
        {"id": "A", "text": "x > 0"},
        {"id": "B", "text": "x < 0"},
        {"id": "C", "text": "x > 0"},  # duplicate of A
        {"id": "D", "text": "x == 0"}
    ]
    seed_maths_question(
        temp_db, "q-dup-opts", topic_id, "Duplicate Options", "What is domain?",
        duplicate_options, "A", "Valid explanation for domain."
    )

    svc = MathsMCQService(database=temp_db)
    with pytest.raises(InvalidMCQStructureError, match="duplicate option choices"):
        svc.get_practice_questions(topic_id=topic_id)


def test_maths_mcq_requires_single_valid_correct_option(temp_db: Database):
    """Verifies that an invalid correct_option_id not in ['A', 'B', 'C', 'D'] is rejected."""
    topic_id = seed_maths_topic(temp_db, "top-maths-key-test", "Calculus")

    valid_options = [
        {"id": "A", "text": "0"},
        {"id": "B", "text": "1"},
        {"id": "C", "text": "undefined"},
        {"id": "D", "text": "infinity"}
    ]
    seed_maths_question(
        temp_db, "q-invalid-key", topic_id, "Invalid Key", "Evaluate lim sin(x)/x",
        valid_options, "Z", "Valid explanation for limit."  # 'Z' is not in options
    )

    svc = MathsMCQService(database=temp_db)
    with pytest.raises(InvalidMCQStructureError, match="does not match available options"):
        svc.get_practice_questions(topic_id=topic_id)


def test_maths_mcq_requires_explanation_in_validator():
    """Verifies QuestionValidator rejects MCQs with missing or trivial explanations."""
    q_dict = {
        "type": "mcq",
        "problem_statement": "If roots of x² - 5x + 6 = 0 are α, β find α² + β²",
        "mcq_options": [
            {"id": "A", "text": "11"},
            {"id": "B", "text": "13"},
            {"id": "C", "text": "15"},
            {"id": "D", "text": "17"}
        ],
        "correct_option_id": "B",
        "explanation": "Short"  # Less than 10 characters
    }
    report = question_validator.validate_maths_mcq_question(q_dict)
    assert not report.is_valid
    assert any("missing a rigorous step-by-step mathematical explanation" in err for err in report.structural_errors)


# =============================================================================
# 2. Deterministic Verification & Distractor Analysis
# =============================================================================
def test_deterministic_verifier_quadratic_vieta():
    """Tests that DeterministicMathsVerifier independently solves and verifies quadratic equations."""
    q_dict = {
        "problem_statement": "If the roots of the quadratic equation x² - 5x + 6 = 0 are α and β, then α² + β² equals:",
        "mcq_options": [
            {"id": "A", "text": "11"},
            {"id": "B", "text": "13"},
            {"id": "C", "text": "15"},
            {"id": "D", "text": "17"}
        ],
        "correct_option_id": "B",
        "explanation": "Standard Vieta solution."
    }

    result = DeterministicMathsVerifier.analyze_question(q_dict)
    verif = result["deterministic_verification"]

    assert verif["is_verified"] is True
    assert verif["domain"] == "algebra_quadratics"
    assert verif["method"] == "vieta_algebraic_identity"
    assert "13" in verif["verified_correct_text"]
    assert len(verif["steps"]) >= 4

    distractors = result["distractor_analysis"]
    assert len(distractors) == 4
    correct_dist = next(d for d in distractors if d.option_id == "B")
    assert correct_dist.is_correct is True

    wrong_dists = [d for d in distractors if d.option_id != "B"]
    for d in wrong_dists:
        assert d.is_correct is False
        assert "Distractor" in d.rationale or "Calculation" in d.rationale or "Sign" in d.rationale


def test_deterministic_verifier_master_theorem():
    """Tests that DeterministicMathsVerifier evaluates divide-and-conquer recurrences."""
    q_dict = {
        "problem_statement": "Consider the recurrence relation T(n) = 2T(n/2) + n. What is the tight asymptotic bound?",
        "mcq_options": [
            {"id": "A", "text": "Theta(n log n)"},
            {"id": "B", "text": "Theta(n)"},
            {"id": "C", "text": "Theta(n^2)"},
            {"id": "D", "text": "Theta(log n)"}
        ],
        "correct_option_id": "A",
        "explanation": "Master theorem case 2."
    }

    result = DeterministicMathsVerifier.analyze_question(q_dict)
    verif = result["deterministic_verification"]
    assert verif["is_verified"] is True
    assert verif["domain"] == "discrete_mathematics_recurrences"
    assert "theta(n log n)" in verif["verified_correct_text"]


# =============================================================================
# 3. Evaluation Endpoint & Responses (Correct, Incorrect, Unanswered)
# =============================================================================
def test_maths_evaluation_correct_answer(temp_db: Database):
    """Verifies evaluating with the correct answer returns 100% score."""
    topic_id = seed_maths_topic(temp_db, "top-maths-eval-1", "Quadratic Equations")
    q_id = seed_maths_question(
        temp_db, "q-eval-1", topic_id, "Quadratic Roots",
        "If the roots of the quadratic equation x² - 5x + 6 = 0 are α and β, then α² + β² equals:",
        [{"id": "A", "text": "11"}, {"id": "B", "text": "13"}, {"id": "C", "text": "15"}, {"id": "D", "text": "17"}],
        "B", "Sum α+β=5, Prod αβ=6. 25-12=13."
    )

    svc = MathsMCQService(database=temp_db)
    req = MathsEvaluateRequest(question_id=q_id, selected_option_id="B", persist_attempt=False)
    resp = svc.evaluate_answer(req)

    assert resp.is_correct is True
    assert resp.is_unanswered is False
    assert resp.score_percent == 100.0
    assert resp.correct_option_id == "B"
    assert resp.selected_option_id == "B"
    assert len(resp.distractor_analysis) == 4


def test_maths_evaluation_incorrect_answer(temp_db: Database):
    """Verifies evaluating with an incorrect option returns 0% score and distractor analysis."""
    topic_id = seed_maths_topic(temp_db, "top-maths-eval-2", "Quadratic Equations")
    q_id = seed_maths_question(
        temp_db, "q-eval-2", topic_id, "Quadratic Roots",
        "If the roots of the quadratic equation x² - 5x + 6 = 0 are α and β, then α² + β² equals:",
        [{"id": "A", "text": "11"}, {"id": "B", "text": "13"}, {"id": "C", "text": "15"}, {"id": "D", "text": "17"}],
        "B", "Sum α+β=5, Prod αβ=6. 25-12=13."
    )

    svc = MathsMCQService(database=temp_db)
    req = MathsEvaluateRequest(question_id=q_id, selected_option_id="A", persist_attempt=False)
    resp = svc.evaluate_answer(req)

    assert resp.is_correct is False
    assert resp.is_unanswered is False
    assert resp.score_percent == 0.0
    assert resp.correct_option_id == "B"
    assert resp.selected_option_id == "A"


def test_maths_evaluation_unanswered_question(temp_db: Database):
    """Verifies that evaluating an unanswered question (None) is marked unanswered."""
    topic_id = seed_maths_topic(temp_db, "top-maths-eval-3", "Quadratic Equations")
    q_id = seed_maths_question(
        temp_db, "q-eval-3", topic_id, "Quadratic Roots",
        "If the roots of the quadratic equation x² - 5x + 6 = 0 are α and β, then α² + β² equals:",
        [{"id": "A", "text": "11"}, {"id": "B", "text": "13"}, {"id": "C", "text": "15"}, {"id": "D", "text": "17"}],
        "B", "Sum α+β=5, Prod αβ=6. 25-12=13."
    )

    svc = MathsMCQService(database=temp_db)
    req = MathsEvaluateRequest(question_id=q_id, selected_option_id=None, persist_attempt=False)
    resp = svc.evaluate_answer(req)

    assert resp.is_correct is False
    assert resp.is_unanswered is True
    assert resp.score_percent == 0.0
    assert resp.selected_option_id is None


# =============================================================================
# 4. Attempt Persistence & Canonical Learning Status Invariant
# =============================================================================
@pytest.mark.parametrize("initial_status", ["not_started", "currently_learning", "learned", "mastered"])
def test_maths_submission_persists_attempt_preserves_learning_status(
    client: TestClient, temp_db: Database, initial_status: str
):
    """
    STRICT ARCHITECTURAL REQUIREMENT:
    Submitting an MCQ attempt MUST persist to the attempts table without
    modifying the canonical topics.learning_status.
    """
    topic_id = f"top-maths-status-{initial_status}"
    seed_maths_topic(temp_db, topic_id, f"Topic {initial_status}", status=initial_status)

    q_id = f"q-status-{initial_status}"
    seed_maths_question(
        temp_db, q_id, topic_id, "Status Test Q", "What is 2+2?",
        [{"id": "A", "text": "3"}, {"id": "B", "text": "4"}, {"id": "C", "text": "5"}, {"id": "D", "text": "6"}],
        "B", "2+2=4."
    )

    # Submit answer via API
    resp = client.post(
        "/api/v1/practice/maths/submit",
        json={"question_id": q_id, "selected_option_id": "B", "time_taken_ms": 1250.0}
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["is_correct"] is True
    assert data["score_percent"] == 100.0

    # 1. Verify attempt persisted in SQLite attempts table
    conn = temp_db.get_connection()
    cur = conn.execute("SELECT * FROM attempts WHERE question_id = ?;", (q_id,))
    attempt = cur.fetchone()
    assert attempt is not None
    assert attempt["subject_id"] == "maths"
    assert attempt["attempt_type"] == "mcq"
    assert attempt["selected_option_id"] == "B"
    assert attempt["is_correct"] == 1
    assert attempt["score_percent"] == 100.0

    # 2. STRICT CHECK: Verify canonical learning status remained 100% untouched
    cur_top = conn.execute("SELECT learning_status FROM topics WHERE id = ?;", (topic_id,))
    final_topic = cur_top.fetchone()
    assert final_topic is not None
    assert final_topic["learning_status"] == initial_status, (
        f"CRITICAL REGRESSION: topics.learning_status was mutated from '{initial_status}' to '{final_topic['learning_status']}'!"
    )


# =============================================================================
# 5. Session Batch Evaluation & Weak Topic Aggregation
# =============================================================================
def test_maths_session_batch_submit(temp_db: Database):
    """Verifies batch practice session submission computes accuracy and records attempts."""
    topic_id = seed_maths_topic(temp_db, "top-maths-session", "Algebraic Progressions")

    q1 = seed_maths_question(
        temp_db, "q-sess-1", topic_id, "Q1", "Prob 1",
        [{"id": "A", "text": "1"}, {"id": "B", "text": "2"}, {"id": "C", "text": "3"}, {"id": "D", "text": "4"}],
        "A", "Explanation 1"
    )
    q2 = seed_maths_question(
        temp_db, "q-sess-2", topic_id, "Q2", "Prob 2",
        [{"id": "A", "text": "10"}, {"id": "B", "text": "20"}, {"id": "C", "text": "30"}, {"id": "D", "text": "40"}],
        "B", "Explanation 2"
    )
    q3 = seed_maths_question(
        temp_db, "q-sess-3", topic_id, "Q3", "Prob 3",
        [{"id": "A", "text": "100"}, {"id": "B", "text": "200"}, {"id": "C", "text": "300"}, {"id": "D", "text": "400"}],
        "C", "Explanation 3"
    )

    svc = MathsMCQService(database=temp_db)
    session_req = MathsSessionSubmitRequest(
        answers=[
            MathsEvaluateRequest(question_id=q1, selected_option_id="A"),  # Correct
            MathsEvaluateRequest(question_id=q2, selected_option_id="C"),  # Incorrect
            MathsEvaluateRequest(question_id=q3, selected_option_id=None)  # Unanswered
        ]
    )

    resp = svc.submit_session(session_req)

    assert resp.total_questions == 3
    assert resp.answered_count == 2
    assert resp.unanswered_count == 1
    assert resp.correct_count == 1
    assert resp.incorrect_count == 1
    assert resp.accuracy_percent == 50.0  # 1/2 answered is 50%
    assert resp.score_percent == pytest.approx(33.33, rel=1e-2)  # 1/3 total is 33.33%


def test_maths_weak_topics_diagnostic_reporting(temp_db: Database):
    """
    Verifies weak topics query aggregates attempt history into diagnostic bands
    without modifying learning status.
    """
    t_weak = seed_maths_topic(temp_db, "top-maths-weak", "Weak Topic (Calculus)", status="not_started")
    t_strong = seed_maths_topic(temp_db, "top-maths-strong", "Strong Topic (Algebra)", status="not_started")

    q_w1 = seed_maths_question(temp_db, "qw1", t_weak, "W1", "P", [{"id": "A", "text": "1"}, {"id": "B", "text": "2"}, {"id": "C", "text": "3"}, {"id": "D", "text": "4"}], "A", "Exp")
    q_s1 = seed_maths_question(temp_db, "qs1", t_strong, "S1", "P", [{"id": "A", "text": "1"}, {"id": "B", "text": "2"}, {"id": "C", "text": "3"}, {"id": "D", "text": "4"}], "A", "Exp")

    svc = MathsMCQService(database=temp_db)

    # 1 pass, 3 fails on weak topic -> 25% accuracy
    svc.evaluate_answer(MathsEvaluateRequest(question_id=q_w1, selected_option_id="A", persist_attempt=True))
    svc.evaluate_answer(MathsEvaluateRequest(question_id=q_w1, selected_option_id="B", persist_attempt=True))
    svc.evaluate_answer(MathsEvaluateRequest(question_id=q_w1, selected_option_id="C", persist_attempt=True))
    svc.evaluate_answer(MathsEvaluateRequest(question_id=q_w1, selected_option_id="D", persist_attempt=True))

    # 4 passes on strong topic -> 100% accuracy
    for _ in range(4):
        svc.evaluate_answer(MathsEvaluateRequest(question_id=q_s1, selected_option_id="A", persist_attempt=True))

    weak_reports = svc.get_weak_topics()
    assert len(weak_reports) == 2

    weak_topic_rep = next(r for r in weak_reports if r.topic_id == t_weak)
    assert weak_topic_rep.accuracy_percent == 25.0
    assert weak_topic_rep.status == "critical_review"

    strong_topic_rep = next(r for r in weak_reports if r.topic_id == t_strong)
    assert strong_topic_rep.accuracy_percent == 100.0
    assert strong_topic_rep.status == "proficient"

    # Verify both topics still have learning_status='not_started'
    conn = temp_db.get_connection()
    cur = conn.execute("SELECT id, learning_status FROM topics WHERE id IN (?, ?);", (t_weak, t_strong))
    for row in cur.fetchall():
        assert row["learning_status"] == "not_started"


# =============================================================================
# 6. Provenance & Review Approval Safeguards
# =============================================================================
def test_maths_excludes_pending_review_and_flagged(temp_db: Database):
    """Verifies practice question retrieval strictly ignores unapproved questions."""
    topic_id = seed_maths_topic(temp_db, "top-maths-prov", "Series")

    seed_maths_question(
        temp_db, "q-prov-verified", topic_id, "Verified Q", "Problem",
        [{"id": "A", "text": "1"}, {"id": "B", "text": "2"}, {"id": "C", "text": "3"}, {"id": "D", "text": "4"}],
        "A", "Explanation", verification_status="verified", provenance="past_exam", provenance_note="2025 Midterm Q3"
    )
    seed_maths_question(
        temp_db, "q-prov-pending", topic_id, "Pending Q", "Problem",
        [{"id": "A", "text": "1"}, {"id": "B", "text": "2"}, {"id": "C", "text": "3"}, {"id": "D", "text": "4"}],
        "A", "Explanation", verification_status="pending_review"
    )
    seed_maths_question(
        temp_db, "q-prov-flagged", topic_id, "Flagged Q", "Problem",
        [{"id": "A", "text": "1"}, {"id": "B", "text": "2"}, {"id": "C", "text": "3"}, {"id": "D", "text": "4"}],
        "A", "Explanation", verification_status="flagged"
    )

    svc = MathsMCQService(database=temp_db)
    questions = svc.get_practice_questions(topic_id=topic_id)

    # Only verified questions must be returned
    assert len(questions) == 1
    assert questions[0].id == "q-prov-verified"
    assert questions[0].provenance == "past_exam"
    assert questions[0].provenance_note == "2025 Midterm Q3"

    # Attempting to fetch pending question raises QuestionNotApprovedError
    with pytest.raises(QuestionNotApprovedError):
        svc.get_question_by_id("q-prov-pending")


def test_practice_router_maths_integration(client: TestClient, temp_db: Database):
    """Verifies that GET /api/v1/practice/questions?subject_id=maths returns approved MCQs."""
    topic_id = seed_maths_topic(temp_db, "top-maths-unified", "Algebra")
    q_id = seed_maths_question(
        temp_db, "q-unified-1", topic_id, "Unified Discovery", "Solve for x",
        [{"id": "A", "text": "1"}, {"id": "B", "text": "2"}, {"id": "C", "text": "3"}, {"id": "D", "text": "4"}],
        "B", "Explanation of solve for x."
    )

    resp = client.get("/api/v1/practice/questions?subject_id=maths")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) >= 1
    found = next((q for q in data if q["id"] == q_id), None)
    assert found is not None
    assert found["type"] == "mcq"
    assert len(found["options"]) == 4

    resp_single = client.get(f"/api/v1/practice/questions/{q_id}")
    assert resp_single.status_code == 200
    assert resp_single.json()["id"] == q_id

