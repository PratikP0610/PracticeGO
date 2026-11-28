import pytest
import sqlite3
import json
from pathlib import Path
from unittest.mock import MagicMock
from fastapi.testclient import TestClient

from app.main import app
from app.database.connection import Database
from app.services.cancellation import cancellation_manager
from app.services.providers.base import ProviderResult
from app.services.question_generation import QuestionGenerationService, QuestionGenerationRequest
from app.database.repositories.questions import QuestionsRepository
from app.models.schemas import QuestionCreate, TestCaseBase


def _seed_topic_and_document(db: Database, topic_id: str, title: str):
    conn = db.get_connection()
    doc_id = f"doc_{topic_id}"
    chk_id = f"chk_{topic_id}"
    conn.execute(
        "INSERT OR REPLACE INTO topics (id, subject_id, title, created_at) VALUES (?, 'ips', ?, '2026-11-09T00:00:00Z');",
        (topic_id, title)
    )
    conn.execute(
        "INSERT OR REPLACE INTO documents (id, subject_id, filename, file_path, mime_type, file_size_bytes, created_at) VALUES (?, 'ips', ?, '/tmp/doc.pdf', 'application/pdf', 1024, '2026-11-09T00:00:00Z');",
        (doc_id, f"{title}.pdf")
    )
    conn.execute(
        "INSERT OR REPLACE INTO document_chunks (id, document_id, chunk_index, page_number, content, token_count, created_at) VALUES (?, ?, 1, 1, ?, 20, '2026-11-09T00:00:00Z');",
        (chk_id, doc_id, f"Core syllabus content for {title}")
    )
    conn.execute(
        "INSERT OR REPLACE INTO document_topic_links (document_id, topic_id, relevance_score, source_snippet, source_pages) VALUES (?, ?, 1.0, ?, '[1]');",
        (doc_id, topic_id, f"Snippet for {title}")
    )
    conn.commit()


def _create_sample_question(repo: QuestionsRepository, q_id: str, topic_id: str, title: str, status: str = "pending_review") -> dict:
    provenance_data = {
        "source_filename": "ArrayList_1.pdf",
        "source_pages": [7],
        "topic_title": "ArrayList Operations",
        "model_name": "gemini-3.8-flash",
        "provider_origin": "cloud_ai",
        "structural_validity": "valid"
    }
    qc = QuestionCreate(
        id=q_id,
        subject_id="ips",
        topic_id=topic_id,
        title=title,
        problem_statement=f"Implement method for {title}.",
        type="coding",
        difficulty="intermediate",
        starter_code="class Solution { int run() { } }",
        reference_solution="class Solution { int run() { return 1; } }",
        explanation="Standard ArrayList implementation.",
        provenance="ai_generated",
        provenance_note=json.dumps(provenance_data),
        verification_status=status, # type: ignore
        test_cases=[
            TestCaseBase(input="1", expected_output="1", is_hidden=False, sort_order=1)
        ]
    )
    return repo.create_question(qc)


# =============================================================================
# Part 1: Pending Question Hydration Tests
# =============================================================================
def test_pending_endpoint_returns_only_pending_review_questions(temp_db: Database, client: TestClient):
    """
    Test 1: GET /api/v1/questions/pending
    Returns only questions with verification_status='pending_review',
    preserving full grounding provenance and test cases.
    """
    _seed_topic_and_document(temp_db, "top_p1", "Generics")
    repo = QuestionsRepository(temp_db)

    _create_sample_question(repo, "q_pend_1", "top_p1", "Generic Box", status="pending_review")
    _create_sample_question(repo, "q_pend_2", "top_p1", "Generic Pair", status="pending_review")
    _create_sample_question(repo, "q_ver_1", "top_p1", "Already Verified Question", status="verified")
    _create_sample_question(repo, "q_flag_1", "top_p1", "Rejected Question", status="flagged")

    res = client.get("/api/v1/questions/pending")
    assert res.status_code == 200
    data = res.json()
    assert len(data) == 2
    ids = [q["id"] for q in data]
    assert "q_pend_1" in ids
    assert "q_pend_2" in ids
    assert "q_ver_1" not in ids
    assert "q_flag_1" not in ids

    # Check metadata and provenance preservation
    q1 = next(q for q in data if q["id"] == "q_pend_1")
    assert q1["verification_status"] == "pending_review"
    assert q1["subject_id"] == "ips"
    assert q1["starter_code"] == "class Solution { int run() { } }"
    assert len(q1["test_cases"]) == 1
    assert "ArrayList_1.pdf" in q1["provenance_note"]


def test_list_questions_supports_verification_status_filter(temp_db: Database, client: TestClient):
    """
    Test 2: GET /api/v1/questions?verification_status=pending_review
    Verifies that the existing /questions endpoint accepts verification_status filtering.
    """
    _seed_topic_and_document(temp_db, "top_p2", "Iterators")
    repo = QuestionsRepository(temp_db)

    _create_sample_question(repo, "q_it_1", "top_p2", "Custom Iterator", status="pending_review")
    _create_sample_question(repo, "q_it_2", "top_p2", "Fast Iterator", status="verified")

    res = client.get("/api/v1/questions?verification_status=pending_review")
    assert res.status_code == 200
    data = res.json()
    assert len(data) == 1
    assert data[0]["id"] == "q_it_1"


# =============================================================================
# Part 2: Review Workflow Tests (Accept, Reject, Edit)
# =============================================================================
def test_review_accept_action_updates_sqlite_status(temp_db: Database, client: TestClient):
    """
    Test 3: Accept updates persisted status.
    PATCH /api/v1/questions/{id}/review with action='accept'
    updates verification_status to 'verified' in SQLite.
    Question is no longer in pending list.
    """
    _seed_topic_and_document(temp_db, "top_p3", "Lambdas")
    repo = QuestionsRepository(temp_db)
    _create_sample_question(repo, "q_lam_1", "top_p3", "Predicate Filter", status="pending_review")

    res = client.patch("/api/v1/questions/q_lam_1/review", json={"action": "accept"})
    assert res.status_code == 200
    body = res.json()
    assert body["verification_status"] == "verified"
    assert body["action_taken"] == "accept"

    # Verify directly in SQLite
    conn = temp_db.get_connection()
    row = conn.execute("SELECT verification_status FROM questions WHERE id = 'q_lam_1';").fetchone()
    assert row[0] == "verified"

    # Verify no longer in pending list
    res_pend = client.get("/api/v1/questions/pending")
    assert not any(q["id"] == "q_lam_1" for q in res_pend.json())


def test_review_reject_action_updates_sqlite_status(temp_db: Database, client: TestClient):
    """
    Test 4: Reject updates persisted status.
    PATCH /api/v1/questions/{id}/review with action='reject'
    updates verification_status to 'flagged' in SQLite.
    """
    _seed_topic_and_document(temp_db, "top_p4", "Streams")
    repo = QuestionsRepository(temp_db)
    _create_sample_question(repo, "q_str_1", "top_p4", "Stream Map", status="pending_review")

    res = client.patch("/api/v1/questions/q_str_1/review", json={"action": "reject"})
    assert res.status_code == 200
    assert res.json()["verification_status"] == "flagged"

    conn = temp_db.get_connection()
    row = conn.execute("SELECT verification_status FROM questions WHERE id = 'q_str_1';").fetchone()
    assert row[0] == "flagged"


def test_review_edit_persists_intended_changes(temp_db: Database, client: TestClient):
    """
    Test 5: Edit persists intended changes.
    PATCH /api/v1/questions/{id}/review with action='edit'
    updates problem_statement, starter_code, and explanation in SQLite,
    and transitions verification_status to 'verified'.
    """
    _seed_topic_and_document(temp_db, "top_p5", "Option Optional")
    repo = QuestionsRepository(temp_db)
    _create_sample_question(repo, "q_opt_1", "top_p5", "Optional FlatMap", status="pending_review")

    edit_payload = {
        "action": "edit",
        "edited_problem_statement": "Refined problem statement for Optional flatMap.",
        "edited_starter_code": "class Solution { public String transform() { return \"\"; } }",
        "edited_explanation": "Detailed explanation of Optional flatMap chaining."
    }
    res = client.patch("/api/v1/questions/q_opt_1/review", json=edit_payload)
    assert res.status_code == 200
    assert res.json()["verification_status"] == "verified"

    conn = temp_db.get_connection()
    row = conn.execute("SELECT problem_statement, starter_code, explanation, verification_status FROM questions WHERE id = 'q_opt_1';").fetchone()
    assert row[0] == "Refined problem statement for Optional flatMap."
    assert row[1] == "class Solution { public String transform() { return \"\"; } }"
    assert row[2] == "Detailed explanation of Optional flatMap chaining."
    assert row[3] == "verified"


# =============================================================================
# Part 3: Cancellation Tests
# =============================================================================
def test_cancellation_endpoint_registers_exact_request_id(client: TestClient):
    """
    Test 6: Cancellation endpoint receives the correct request ID.
    POST /api/v1/questions/cancel records the client_request_id in cancellation_manager.
    """
    req_id = "client_req_cancellation_test_001"
    res = client.post("/api/v1/questions/cancel", json={"client_request_id": req_id})
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "cancellation_requested"
    assert data["client_request_id"] == req_id
    assert cancellation_manager.is_cancelled(req_id) is True


def test_cancellation_preserves_partial_response_and_does_not_report_zero(temp_db: Database, monkeypatch: pytest.MonkeyPatch):
    """
    Test 7 & 8: Cancellation preserves already committed questions and does not falsely report zero saved questions.
    Target: 6 (chunks [3, 3]).
    Sub-batch 1 persists 3 questions.
    Client cancels immediately after sub-batch 1.
    Response: status='partial', cancelled=True, persisted_count=3, questions length=3.
    SQLite has 3 questions.
    """
    _seed_topic_and_document(temp_db, "top_p7", "Concurrency")
    service = QuestionGenerationService(database=temp_db)
    client_req_id = "req_cancel_stage2c_test"

    sb1_q = [
        {
            "title": "Thread Synchronization 1",
            "problem_statement": "Implement synchronizer 1.",
            "type": "coding",
            "difficulty": "intermediate",
            "starter_code": "class Solution { int run() { } }",
            "reference_solution": "class Solution { int run() { return 1; } }",
            "test_cases": [{"input": "1", "expected_output": "1"}]
        },
        {
            "title": "Thread Synchronization 2",
            "problem_statement": "Implement synchronizer 2.",
            "type": "coding",
            "difficulty": "intermediate",
            "starter_code": "class Solution { int run() { } }",
            "reference_solution": "class Solution { int run() { return 1; } }",
            "test_cases": [{"input": "1", "expected_output": "1"}]
        },
        {
            "title": "Thread Synchronization 3",
            "problem_statement": "Implement synchronizer 3.",
            "type": "coding",
            "difficulty": "intermediate",
            "starter_code": "class Solution { int run() { } }",
            "reference_solution": "class Solution { int run() { return 1; } }",
            "test_cases": [{"input": "1", "expected_output": "1"}]
        }
    ]

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True
    mock_provider.generate_questions.return_value = ProviderResult(
        success=True, questions=sb1_q, provider_name="gemini", model_identifier="gemini-3.8-flash"
    )
    service.gemini_provider = mock_provider

    orig_persist = service._persist_sub_batch_questions

    def _persist_and_cancel(*args, **kwargs):
        res = orig_persist(*args, **kwargs)
        service.cancellation_manager.request_cancellation(client_req_id)
        return res

    monkeypatch.setattr(service, "_persist_sub_batch_questions", _persist_and_cancel)

    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=["top_p7"],
        difficulty="intermediate",
        target_count=6,
        provider_mode="cloud_ai",
        cloud_consent=True,
        client_request_id=client_req_id
    )
    resp = service.generate_questions(req)

    assert resp.status == "partial"
    assert resp.cancelled is True
    assert resp.persisted_count == 3
    assert resp.remaining_count == 3
    assert len(resp.questions) == 3
    assert resp.is_partial is True

    # Database contains exactly the 3 committed questions
    conn = temp_db.get_connection()
    count = conn.execute("SELECT count(*) FROM questions WHERE topic_id = 'top_p7';").fetchone()[0]
    assert count == 3


# =============================================================================
# Part 4: Idempotency Replay & Key Management
# =============================================================================
def test_idempotency_replay_preserves_questions_without_duplicates(temp_db: Database):
    """
    Test 9: Idempotency cached replay preserves questions without duplicate cards.
    First call generates and persists 2 questions with idempotency_key.
    Second call with the same idempotency_key replays the completed result.
    Database contains exactly 2 questions.
    """
    _seed_topic_and_document(temp_db, "top_p9", "Design Patterns")
    service = QuestionGenerationService(database=temp_db)
    idemp_key = "idemp_stage2c_replay_001"

    two_q = [
        {
            "title": "Singleton Pattern",
            "problem_statement": "Implement thread-safe singleton.",
            "type": "coding",
            "difficulty": "intermediate",
            "starter_code": "class Solution { int run() { } }",
            "reference_solution": "class Solution { int run() { return 1; } }",
            "test_cases": [{"input": "1", "expected_output": "1"}]
        },
        {
            "title": "Factory Pattern",
            "problem_statement": "Implement abstract factory.",
            "type": "coding",
            "difficulty": "intermediate",
            "starter_code": "class Solution { int run() { } }",
            "reference_solution": "class Solution { int run() { return 1; } }",
            "test_cases": [{"input": "1", "expected_output": "1"}]
        }
    ]

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True
    mock_provider.generate_questions.return_value = ProviderResult(
        success=True, questions=two_q, provider_name="gemini", model_identifier="gemini-3.8-flash"
    )
    service.gemini_provider = mock_provider

    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=["top_p9"],
        difficulty="intermediate",
        target_count=2,
        provider_mode="cloud_ai",
        cloud_consent=True,
        idempotency_key=idemp_key
    )

    resp1 = service.generate_questions(req)
    assert resp1.status == "completed"
    assert resp1.persisted_count == 2

    # Replay request with same key returns cached result
    resp2 = service.generate_questions(req)
    assert resp2.status == "completed"
    assert resp2.total_generated == 2
    assert len(resp2.questions) == 2
    assert resp2.batch_id == resp1.batch_id

    # Database still has exactly 2 questions (no duplicates created on replay)
    conn = temp_db.get_connection()
    count = conn.execute("SELECT count(*) FROM questions WHERE topic_id = 'top_p9';").fetchone()[0]
    assert count == 2
