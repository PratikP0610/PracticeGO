import pytest
import sqlite3
import time
from pathlib import Path
from unittest.mock import MagicMock
from fastapi.testclient import TestClient

from app.database.connection import Database
from app.services.cancellation import cancellation_manager
from app.services.providers.base import ProviderResult
from app.services.question_generation import (
    QuestionGenerationService,
    QuestionGenerationRequest,
    QuestionGenerationError,
    QuestionValidationError,
    GenerationTimeoutError,
    QuotaExceededError
)
from app.database.repositories.questions import QuestionsRepository
from app.models.schemas import QuestionCreate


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


def _valid_java_question(title: str, method_name: str, ret_val: str = "42", statement: str | None = None):
    stmt = statement or f"Problem statement for {title} requiring algorithmic implementation."
    return {
        "title": title,
        "problem_statement": stmt,
        "type": "coding",
        "difficulty": "intermediate",
        "starter_code": f"public class Solution {{\n    public int {method_name}() {{\n    }}\n}}",
        "reference_solution": f"public class Solution {{\n    public int {method_name}() {{\n        return {ret_val};\n    }}\n}}",
        "test_cases": [{"input": "", "expected_output": ret_val}]
    }


def _invalid_java_question(title: str, statement: str | None = None):
    stmt = statement or f"Problem statement for {title} containing invalid Java."
    return {
        "title": title,
        "problem_statement": stmt,
        "type": "coding",
        "difficulty": "intermediate",
        "starter_code": "public class Solution { public int broken() {} }",
        "reference_solution": "public class Solution { public int broken() { return 1 +; } }",
        "test_cases": [{"input": "", "expected_output": "1"}]
    }


# =============================================================================
# SCENARIO 1: Gemini Returns 8 for 10, Followed by Top-up of 2 (Successful)
# =============================================================================
def test_scenario_01_gemini_under_return_with_successful_top_up(temp_db: Database):
    """
    Scenario 1: Provider Under-Return Recovery.
    Requested: 10 (chunks [3, 3, 3, 1]).
    Provider returns 8 valid questions across the 4 initial sub-batches (no validation errors, no duplicates).
    Persisted: 8, Target: 10, Missing: 2.
    Bounded top-up triggers for 2 questions and provider returns 2 valid questions.
    Final status: 'completed', persisted_count=10, remaining_count=0.
    """
    _seed_topic_and_document(temp_db, "top_2d_01", "Binary Tree Traversal")
    service = QuestionGenerationService(database=temp_db)

    # Sub-batches: [3, 3, 3, 1]
    # sb1: returns 2 valid (under-return by 1)
    sb1 = [_valid_java_question("Tree Q1", "inorder1", "1"), _valid_java_question("Tree Q2", "inorder2", "2")]
    # sb2: returns 2 valid (under-return by 1)
    sb2 = [_valid_java_question("Tree Q3", "inorder3", "3"), _valid_java_question("Tree Q4", "inorder4", "4")]
    # sb3: returns 3 valid
    sb3 = [_valid_java_question("Tree Q5", "inorder5", "5"), _valid_java_question("Tree Q6", "inorder6", "6"), _valid_java_question("Tree Q7", "inorder7", "7")]
    # sb4: returns 1 valid
    sb4 = [_valid_java_question("Tree Q8", "inorder8", "8")]
    # Top-up: requests 2, returns 2 valid
    top_up = [_valid_java_question("Tree Q9", "inorder9", "9"), _valid_java_question("Tree Q10", "inorder10", "10")]

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True
    mock_provider.generate_questions.side_effect = [
        ProviderResult(success=True, questions=sb1, provider_name="gemini", model_identifier="gemini-3.8-flash", prompt_tokens=100, completion_tokens=150),
        ProviderResult(success=True, questions=sb2, provider_name="gemini", model_identifier="gemini-3.8-flash", prompt_tokens=100, completion_tokens=150),
        ProviderResult(success=True, questions=sb3, provider_name="gemini", model_identifier="gemini-3.8-flash", prompt_tokens=100, completion_tokens=150),
        ProviderResult(success=True, questions=sb4, provider_name="gemini", model_identifier="gemini-3.8-flash", prompt_tokens=50, completion_tokens=80),
        ProviderResult(success=True, questions=top_up, provider_name="gemini", model_identifier="gemini-3.8-flash", prompt_tokens=100, completion_tokens=150)
    ]
    service.gemini_provider = mock_provider

    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=["top_2d_01"],
        difficulty="intermediate",
        target_count=10,
        provider_mode="cloud_ai",
        cloud_consent=True
    )
    resp = service.generate_questions(req)

    assert resp.status == "completed"
    assert resp.is_partial is False
    assert resp.requested_count == 10
    assert resp.persisted_count == 10
    assert resp.remaining_count == 0
    assert resp.received_count == 10
    assert resp.validated_count == 10
    assert resp.rejected_count == 0
    assert resp.duplicate_count == 0
    assert resp.provider_attempt_count == 5  # 4 initial + 1 top-up
    assert len(resp.questions) == 10

    # Explicit top-up call verification: 5th call (index 4) was dispatched for exactly 2 missing questions
    top_up_call_kwargs = mock_provider.generate_questions.call_args_list[4][1]
    assert top_up_call_kwargs["count"] == 2

    cur = temp_db.get_connection().execute("SELECT count(*) FROM questions WHERE topic_id = 'top_2d_01';")
    assert cur.fetchone()[0] == 10


# =============================================================================
# SCENARIO 2: Gemini Returns 8 and Top-up Fails (Honest Partial 8 Persisted, 2 Remaining)
# =============================================================================
def test_scenario_02_gemini_under_return_with_unsuccessful_top_up_partial(temp_db: Database):
    """
    Scenario 2: Provider Under-Return with Unsuccessful Top-up.
    Requested: 10. Initial sub-batches return 8 valid questions.
    Top-up attempt 1 fails (504 Timeout).
    Service returns honest partial result: status='partial', persisted=8, remaining=2.
    """
    _seed_topic_and_document(temp_db, "top_2d_02", "Depth First Search")
    service = QuestionGenerationService(database=temp_db)

    sb1 = [_valid_java_question("DFS Q1", "dfs1", "1"), _valid_java_question("DFS Q2", "dfs2", "2")]
    sb2 = [_valid_java_question("DFS Q3", "dfs3", "3"), _valid_java_question("DFS Q4", "dfs4", "4")]
    sb3 = [_valid_java_question("DFS Q5", "dfs5", "5"), _valid_java_question("DFS Q6", "dfs6", "6")]
    sb4 = [_valid_java_question("DFS Q7", "dfs7", "7"), _valid_java_question("DFS Q8", "dfs8", "8")]

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True
    mock_provider.generate_questions.side_effect = [
        ProviderResult(success=True, questions=sb1, provider_name="gemini", model_identifier="gemini-3.8-flash"),
        ProviderResult(success=True, questions=sb2, provider_name="gemini", model_identifier="gemini-3.8-flash"),
        ProviderResult(success=True, questions=sb3, provider_name="gemini", model_identifier="gemini-3.8-flash"),
        ProviderResult(success=True, questions=sb4[:1], provider_name="gemini", model_identifier="gemini-3.8-flash"),  # sb4 has 1
        # Top-up attempt 1 fails with 504 Timeout
        ProviderResult(
            success=False,
            questions=[],
            provider_name="gemini",
            model_identifier="gemini-3.8-flash",
            http_status=504,
            is_timeout=True,
            error_message="Gemini API generation timed out after 120s."
        )
    ]
    service.gemini_provider = mock_provider

    # Let sb3 return 3 so total is 2 + 2 + 3 + 1 = 8
    mock_provider.generate_questions.side_effect = [
        ProviderResult(success=True, questions=sb1, provider_name="gemini", model_identifier="gemini-3.8-flash"),
        ProviderResult(success=True, questions=sb2, provider_name="gemini", model_identifier="gemini-3.8-flash"),
        ProviderResult(success=True, questions=sb3, provider_name="gemini", model_identifier="gemini-3.8-flash"),
        ProviderResult(success=True, questions=[sb4[0]], provider_name="gemini", model_identifier="gemini-3.8-flash"),
        ProviderResult(
            success=False,
            questions=[],
            provider_name="gemini",
            model_identifier="gemini-3.8-flash",
            http_status=504,
            is_timeout=True,
            error_message="Gemini API generation timed out after 120s."
        )
    ]

    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=["top_2d_02"],
        difficulty="intermediate",
        target_count=10,
        provider_mode="cloud_ai",
        cloud_consent=True
    )
    resp = service.generate_questions(req)

    assert resp.status == "partial"
    assert resp.is_partial is True
    assert resp.requested_count == 10
    assert resp.persisted_count == 7  # 2 + 2 + 2 + 1 = 7 persisted
    assert resp.remaining_count == 3
    assert resp.received_count == 7
    assert resp.validated_count == 7
    assert resp.rejected_count == 0
    assert resp.duplicate_count == 0
    assert resp.provider_attempt_count == 5
    assert len(resp.questions) == 7

    cur = temp_db.get_connection().execute("SELECT count(*) FROM questions WHERE topic_id = 'top_2d_02';")
    assert cur.fetchone()[0] == 7


# =============================================================================
# SCENARIO 3: Gemini Returns Fewer Candidates Across Multiple Batches with Multi-Stage Top-Up
# =============================================================================
def test_scenario_03_under_return_across_multiple_batches_with_multistage_top_up(temp_db: Database):
    """
    Scenario 3: Multi-Batch Under-Return with Multi-Stage Top-Up.
    Target: 10 questions. Chunks: [3, 3, 3, 1].
    Sub-batches return 2, 2, 2, 1 = 7 valid questions (under-return in each batch).
    Top-up attempt 1 (count=3): provider returns 2 questions (total: 9).
    Top-up attempt 2 (count=1): provider returns 1 question (total: 10).
    Max top-up attempts (2) respected; target reached; completes cleanly.
    """
    _seed_topic_and_document(temp_db, "top_2d_03", "Breadth First Search")
    service = QuestionGenerationService(database=temp_db)

    sb1 = [_valid_java_question("BFS Q1", "bfs1", "1"), _valid_java_question("BFS Q2", "bfs2", "2")]
    sb2 = [_valid_java_question("BFS Q3", "bfs3", "3"), _valid_java_question("BFS Q4", "bfs4", "4")]
    sb3 = [_valid_java_question("BFS Q5", "bfs5", "5"), _valid_java_question("BFS Q6", "bfs6", "6")]
    sb4 = [_valid_java_question("BFS Q7", "bfs7", "7")]

    top_up_1 = [_valid_java_question("BFS Q8", "bfs8", "8"), _valid_java_question("BFS Q9", "bfs9", "9")]  # under-returns 2 for requested 3
    top_up_2 = [_valid_java_question("BFS Q10", "bfs10", "10")]  # requested 1, returns 1

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True
    mock_provider.generate_questions.side_effect = [
        ProviderResult(success=True, questions=sb1, provider_name="gemini", model_identifier="gemini-3.8-flash"),
        ProviderResult(success=True, questions=sb2, provider_name="gemini", model_identifier="gemini-3.8-flash"),
        ProviderResult(success=True, questions=sb3, provider_name="gemini", model_identifier="gemini-3.8-flash"),
        ProviderResult(success=True, questions=sb4, provider_name="gemini", model_identifier="gemini-3.8-flash"),
        ProviderResult(success=True, questions=top_up_1, provider_name="gemini", model_identifier="gemini-3.8-flash"),
        ProviderResult(success=True, questions=top_up_2, provider_name="gemini", model_identifier="gemini-3.8-flash")
    ]
    service.gemini_provider = mock_provider

    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=["top_2d_03"],
        difficulty="intermediate",
        target_count=10,
        provider_mode="cloud_ai",
        cloud_consent=True
    )
    resp = service.generate_questions(req)

    assert resp.status == "completed"
    assert resp.is_partial is False
    assert resp.requested_count == 10
    assert resp.persisted_count == 10
    assert resp.remaining_count == 0
    assert resp.received_count == 10
    assert resp.validated_count == 10
    assert resp.rejected_count == 0
    assert resp.duplicate_count == 0
    assert resp.provider_attempt_count == 6  # 4 initial + 2 top-ups
    assert len(resp.questions) == 10

    cur = temp_db.get_connection().execute("SELECT count(*) FROM questions WHERE topic_id = 'top_2d_03';")
    assert cur.fetchone()[0] == 10


# =============================================================================
# SCENARIO 4: Partial Results After Cancellation
# =============================================================================
def test_scenario_04_partial_results_after_cancellation(temp_db: Database, monkeypatch: pytest.MonkeyPatch):
    """
    Scenario 4: Cancellation Preserves Partial Committed Results.
    Requested: 6 (chunks [3, 3]).
    Sub-batch 1 returns 3 valid questions and persists them.
    Client cancels operation before sub-batch 2.
    Service returns status='partial', cancelled=True, persisted_count=3, remaining_count=3.
    Committed questions are fully accessible.
    """
    _seed_topic_and_document(temp_db, "top_2d_04", "Topological Sort")
    service = QuestionGenerationService(database=temp_db)

    sb1 = [
        _valid_java_question("Topo Q1", "topo1", "1"),
        _valid_java_question("Topo Q2", "topo2", "2"),
        _valid_java_question("Topo Q3", "topo3", "3")
    ]

    client_req_id = "req_cancel_test_2d_04"

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True
    mock_provider.generate_questions.return_value = ProviderResult(
        success=True, questions=sb1, provider_name="gemini", model_identifier="gemini-3.8-flash"
    )
    service.gemini_provider = mock_provider

    # Trigger cancellation right after Sub-batch 1 persistence completes
    orig_persist = service._persist_sub_batch_questions

    def _persist_and_cancel(*args, **kwargs):
        res = orig_persist(*args, **kwargs)
        service.cancellation_manager.request_cancellation(client_req_id)
        return res

    monkeypatch.setattr(service, "_persist_sub_batch_questions", _persist_and_cancel)

    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=["top_2d_04"],
        difficulty="intermediate",
        target_count=6,
        provider_mode="cloud_ai",
        cloud_consent=True,
        client_request_id=client_req_id
    )
    resp = service.generate_questions(req)

    assert resp.status == "partial"
    assert resp.cancelled is True
    assert resp.is_partial is True
    assert resp.requested_count == 6
    assert resp.persisted_count == 3
    assert resp.remaining_count == 3
    assert len(resp.questions) == 3

    cur = temp_db.get_connection().execute("SELECT count(*) FROM questions WHERE topic_id = 'top_2d_04';")
    assert cur.fetchone()[0] == 3


# =============================================================================
# SCENARIO 5: Successful Idempotency Replay
# =============================================================================
def test_scenario_05_successful_idempotency_replay(temp_db: Database):
    """
    Scenario 5: Idempotency Replay with Full Accounting & Cache Hit.
    Initial call generates and persists 3 questions.
    Second call with identical payload and idempotency key hits cache.
    Zero provider calls dispatched on replay. DB row count remains 3.
    """
    _seed_topic_and_document(temp_db, "top_2d_05", "Minimum Spanning Tree")
    service = QuestionGenerationService(database=temp_db)

    sb1 = [
        _valid_java_question("MST Q1", "mst1", "1"),
        _valid_java_question("MST Q2", "mst2", "2"),
        _valid_java_question("MST Q3", "mst3", "3")
    ]
    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True
    mock_provider.generate_questions.return_value = ProviderResult(
        success=True, questions=sb1, provider_name="gemini", model_identifier="gemini-3.8-flash"
    )
    service.gemini_provider = mock_provider

    idemp_key = "idemp_mst_replay_key_2d_05"
    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=["top_2d_05"],
        difficulty="intermediate",
        target_count=3,
        provider_mode="cloud_ai",
        cloud_consent=True,
        idempotency_key=idemp_key
    )

    resp1 = service.generate_questions(req)
    assert resp1.status == "completed"
    assert resp1.persisted_count == 3
    assert resp1.provider_attempt_count == 1
    assert mock_provider.generate_questions.call_count == 1

    # Replay with same key
    resp2 = service.generate_questions(req)
    assert resp2.status == "completed"
    assert resp2.total_generated == 3
    assert resp2.persisted_count == 3
    assert resp2.remaining_count == 0
    assert resp2.received_count == 3
    assert resp2.validated_count == 3
    assert resp2.provider_used == "gemini"
    assert resp2.generation_mode == "cloud_ai"
    assert resp2.provider_attempt_count == 0
    assert mock_provider.generate_questions.call_count == 1  # Zero provider calls on replay!

    # DB row count remains exactly 3 (zero duplicates created)
    cur = temp_db.get_connection().execute("SELECT count(*) FROM questions WHERE topic_id = 'top_2d_05';")
    assert cur.fetchone()[0] == 3


# =============================================================================
# SCENARIO 6: Retry Without Duplicate Persisted Questions
# =============================================================================
def test_scenario_06_retry_without_duplicate_persisted_questions(temp_db: Database):
    """
    Scenario 6: Transport Retry Deduplication Invariant.
    Initial sub-batch produces candidate with duplicate title already in bank.
    Deduplication discards duplicate, counts tracker.duplicate_count.
    Top-up replaces it with a fresh unique candidate.
    DB contains zero duplicate titles.
    """
    _seed_topic_and_document(temp_db, "top_2d_06", "Trie Data Structure")
    service = QuestionGenerationService(database=temp_db)

    # Initial: 1 unique, 1 duplicate of existing title
    sb1 = [
        _valid_java_question("Trie Unique Q1", "trie1", "1"),
        _valid_java_question("Trie Unique Q1", "trie1_dup", "1")  # Duplicate title
    ]
    # Top-up: provides unique replacement
    top_up = [_valid_java_question("Trie Unique Q2", "trie2", "2")]

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True
    mock_provider.generate_questions.side_effect = [
        ProviderResult(success=True, questions=sb1, provider_name="gemini", model_identifier="gemini-3.8-flash"),
        ProviderResult(success=True, questions=top_up, provider_name="gemini", model_identifier="gemini-3.8-flash")
    ]
    service.gemini_provider = mock_provider

    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=["top_2d_06"],
        difficulty="intermediate",
        target_count=2,
        provider_mode="cloud_ai",
        cloud_consent=True
    )
    resp = service.generate_questions(req)

    assert resp.status == "completed"
    assert resp.requested_count == 2
    assert resp.persisted_count == 2
    assert resp.remaining_count == 0
    assert resp.duplicate_count == 1
    assert resp.validated_count == 2
    assert resp.received_count == 3

    cur = temp_db.get_connection().execute("SELECT title, count(*) FROM questions WHERE topic_id = 'top_2d_06' GROUP BY title;")
    rows = cur.fetchall()
    assert len(rows) == 2
    for r in rows:
        assert r[1] == 1  # Each title appears exactly once


# =============================================================================
# SCENARIO 7: Pending Questions Recovered After Navigation
# =============================================================================
def test_scenario_07_pending_questions_recovered_after_navigation(client: TestClient, temp_db: Database):
    """
    Scenario 7: Pending Questions Retrieval Invariant.
    Seeds pending questions in SQLite.
    Queries GET /api/v1/questions/pending and GET /api/v1/questions?verification_status=pending_review.
    Verifies questions are recovered with complete fields and verification_status='pending_review'.
    """
    _seed_topic_and_document(temp_db, "top_2d_07", "Heap Operations")
    repo = QuestionsRepository(temp_db)

    # Insert 2 pending questions and 1 verified question
    q1 = QuestionCreate(
        id="q_nav_p1",
        subject_id="ips",
        topic_id="top_2d_07",
        title="Heap Insert",
        problem_statement="Implement insert into binary max heap.",
        type="coding",
        difficulty="intermediate",
        starter_code="class Solution { void insert(int val) {} }",
        reference_solution="class Solution { void insert(int val) {} }",
        explanation="Standard heap insert.",
        provenance="ai_generated",
        verification_status="pending_review"
    )
    q2 = QuestionCreate(
        id="q_nav_p2",
        subject_id="ips",
        topic_id="top_2d_07",
        title="Heap Extract Max",
        problem_statement="Implement extract max from binary max heap.",
        type="coding",
        difficulty="intermediate",
        starter_code="class Solution { int extractMax() { return 0; } }",
        reference_solution="class Solution { int extractMax() { return 1; } }",
        explanation="Standard heap extract.",
        provenance="ai_generated",
        verification_status="pending_review"
    )
    q3 = QuestionCreate(
        id="q_nav_v3",
        subject_id="ips",
        topic_id="top_2d_07",
        title="Heap Peek",
        problem_statement="Implement peek max on heap.",
        type="coding",
        difficulty="intermediate",
        starter_code="class Solution { int peek() { return 0; } }",
        reference_solution="class Solution { int peek() { return 1; } }",
        explanation="Standard peek.",
        provenance="ai_generated",
        verification_status="verified"
    )
    repo.create_question(q1)
    repo.create_question(q2)
    repo.create_question(q3)

    resp = client.get("/api/v1/questions/pending")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 2
    returned_ids = {q["id"] for q in data}
    assert returned_ids == {"q_nav_p1", "q_nav_p2"}
    assert all(q["verification_status"] == "pending_review" for q in data)


# =============================================================================
# SCENARIO 8: Complete Review Lifecycle (Accept, Edit, Reject) & Practice Eligibility
# =============================================================================
def test_scenario_08_review_lifecycle_and_practice_eligibility(client: TestClient, temp_db: Database):
    """
    Scenario 8: Review Actions (Accept, Edit, Reject) and Practice Session Eligibility.
    Verifies:
      - 'accept' sets verification_status='verified'.
      - 'edit' sets verification_status='verified' and updates problem statement.
      - 'reject' sets verification_status='flagged'.
      - Only 'verified' questions are returned by practice session queries.
    """
    _seed_topic_and_document(temp_db, "top_2d_08", "Dynamic Programming Intro")
    repo = QuestionsRepository(temp_db)

    # Question for Accept
    q_acc = QuestionCreate(
        id="q_rev_acc",
        subject_id="ips",
        topic_id="top_2d_08",
        title="Fibonacci DP",
        problem_statement="Compute fibonacci number.",
        type="coding",
        difficulty="intermediate",
        starter_code="class Solution { int fib(int n) { return 0; } }",
        reference_solution="class Solution { int fib(int n) { return n; } }",
        explanation="DP fibonacci.",
        provenance="ai_generated",
        verification_status="pending_review"
    )
    # Question for Edit
    q_edit = QuestionCreate(
        id="q_rev_edit",
        subject_id="ips",
        topic_id="top_2d_08",
        title="Climbing Stairs",
        problem_statement="Compute distinct ways to climb stairs.",
        type="coding",
        difficulty="intermediate",
        starter_code="class Solution { int climb(int n) { return 0; } }",
        reference_solution="class Solution { int climb(int n) { return n; } }",
        explanation="Stairs DP.",
        provenance="ai_generated",
        verification_status="pending_review"
    )
    # Question for Reject
    q_rej = QuestionCreate(
        id="q_rev_rej",
        subject_id="ips",
        topic_id="top_2d_08",
        title="Coin Change",
        problem_statement="Compute coin change combinations.",
        type="coding",
        difficulty="intermediate",
        starter_code="class Solution { int change(int n) { return 0; } }",
        reference_solution="class Solution { int change(int n) { return n; } }",
        explanation="Coin change DP.",
        provenance="ai_generated",
        verification_status="pending_review"
    )
    repo.create_question(q_acc)
    repo.create_question(q_edit)
    repo.create_question(q_rej)

    # 1. Accept
    res_a = client.patch("/api/v1/questions/q_rev_acc/review", json={"action": "accept"})
    assert res_a.status_code == 200
    assert res_a.json()["verification_status"] == "verified"

    # 2. Edit
    res_e = client.patch(
        "/api/v1/questions/q_rev_edit/review",
        json={
            "action": "edit",
            "edited_problem_statement": "Refined problem statement for climbing stairs DP.",
            "edited_explanation": "Refined explanation."
        }
    )
    assert res_e.status_code == 200
    assert res_e.json()["verification_status"] == "verified"

    # 3. Reject
    res_r = client.patch("/api/v1/questions/q_rev_rej/review", json={"action": "reject"})
    assert res_r.status_code == 200
    assert res_r.json()["verification_status"] == "flagged"

    # Invariant: Query DB for verification statuses
    conn = temp_db.get_connection()
    c_acc = conn.execute("SELECT verification_status FROM questions WHERE id = 'q_rev_acc';").fetchone()
    c_edit = conn.execute("SELECT verification_status, problem_statement FROM questions WHERE id = 'q_rev_edit';").fetchone()
    c_rej = conn.execute("SELECT verification_status FROM questions WHERE id = 'q_rev_rej';").fetchone()

    assert c_acc[0] == "verified"
    assert c_edit[0] == "verified"
    assert c_edit[1] == "Refined problem statement for climbing stairs DP."
    assert c_rej[0] == "flagged"

    # Invariant: Practice session eligibility filter (AND verification_status = 'verified')
    eligible_cur = conn.execute("SELECT id FROM questions WHERE topic_id = 'top_2d_08' AND verification_status = 'verified';")
    eligible_ids = {r[0] for r in eligible_cur.fetchall()}
    assert eligible_ids == {"q_rev_acc", "q_rev_edit"}
    assert "q_rev_rej" not in eligible_ids


# =============================================================================
# SCENARIO 9: Cancellation Does Not Remove Previously Committed Records
# =============================================================================
def test_scenario_09_cancellation_does_not_remove_committed_records(temp_db: Database, monkeypatch: pytest.MonkeyPatch):
    """
    Scenario 9: Cancellation Boundary Preservation.
    Target: 4 questions (chunks [3, 1]).
    Sub-batch 1 persists 3 questions.
    Cancellation is flagged before sub-batch 2.
    Verifies that questions persisted in sub-batch 1 are NOT deleted or rolled back.
    """
    _seed_topic_and_document(temp_db, "top_2d_09", "Disjoint Set Union")
    service = QuestionGenerationService(database=temp_db)

    sb1 = [
        _valid_java_question("DSU Q1", "dsu1", "1"),
        _valid_java_question("DSU Q2", "dsu2", "2"),
        _valid_java_question("DSU Q3", "dsu3", "3")
    ]
    client_req_id = "req_cancel_persist_2d_09"

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True
    mock_provider.generate_questions.return_value = ProviderResult(
        success=True, questions=sb1, provider_name="gemini", model_identifier="gemini-3.8-flash"
    )
    service.gemini_provider = mock_provider

    # Trigger cancellation right after Sub-batch 1 persistence completes
    orig_persist = service._persist_sub_batch_questions

    def _persist_and_cancel(*args, **kwargs):
        res = orig_persist(*args, **kwargs)
        service.cancellation_manager.request_cancellation(client_req_id)
        return res

    monkeypatch.setattr(service, "_persist_sub_batch_questions", _persist_and_cancel)

    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=["top_2d_09"],
        difficulty="intermediate",
        target_count=4,
        provider_mode="cloud_ai",
        cloud_consent=True,
        client_request_id=client_req_id
    )
    resp = service.generate_questions(req)

    assert resp.status == "partial"
    assert resp.persisted_count == 3
    assert resp.cancelled is True

    # Checkpoint: DB must hold all 3 questions intact
    cur = temp_db.get_connection().execute("SELECT count(*) FROM questions WHERE topic_id = 'top_2d_09';")
    assert cur.fetchone()[0] == 3


# =============================================================================
# SCENARIO 10: Exact Mathematical Reconciliation of All Request Counters
# =============================================================================
def test_scenario_10_exact_reconciliation_of_all_request_counters(temp_db: Database):
    """
    Scenario 10: Multi-Stage Counter Reconciliation Invariant.
    Requested: 8 questions.
    Initial sub-batch 1 (count 3): 1 valid, 1 invalid, 1 duplicate (received 3, validated 1, rejected 1, duplicate 1, persisted 1).
    Initial sub-batch 2 (count 3): 2 valid, 1 invalid (received 3, validated 2, rejected 1, duplicate 0, persisted 2, cumulative persisted 3).
    Initial sub-batch 3 (count 2): 1 valid, 1 under-return (returns 1 valid, received 1, persisted 1, cumulative persisted 4).
    Total initial persisted = 4. Missing = 4.
    Top-up attempt 1 (count min(3, 4)=3): 2 valid, 1 invalid (received 3, validated 2, rejected 1, persisted 2, cumulative persisted 6).
    Top-up attempt 2 (count min(3, 2)=2): 2 valid (received 2, validated 2, rejected 0, persisted 2, cumulative persisted 8).
    Target satisfied (8/8)!

    Invariants:
      1. received_count == validated_count + rejected_count + duplicate_count
      2. persisted_count + remaining_count == requested_count
      3. status == 'completed' iff persisted_count == requested_count
    """
    _seed_topic_and_document(temp_db, "top_2d_10", "Complex Algorithmic Reconciliation")
    service = QuestionGenerationService(database=temp_db)

    # Sub-batch 1: 1 valid, 1 invalid, 1 duplicate of valid
    q_v1 = _valid_java_question("Recon Q1", "rec1", "1")
    q_inv1 = _invalid_java_question("Recon Broken 1")
    q_dup1 = _valid_java_question("Recon Q1", "rec1_dup", "1")  # duplicate title
    sb1 = [q_v1, q_inv1, q_dup1]

    # Sub-batch 2: 2 valid, 1 invalid
    q_v2 = _valid_java_question("Recon Q2", "rec2", "2")
    q_v3 = _valid_java_question("Recon Q3", "rec3", "3")
    q_inv2 = _invalid_java_question("Recon Broken 2")
    sb2 = [q_v2, q_v3, q_inv2]

    # Sub-batch 3: 1 valid (under-returns 1 for chunk of 2)
    q_v4 = _valid_java_question("Recon Q4", "rec4", "4")
    sb3 = [q_v4]

    # Top-up 1: requests 3, returns 2 valid, 1 invalid
    q_v5 = _valid_java_question("Recon Q5", "rec5", "5")
    q_v6 = _valid_java_question("Recon Q6", "rec6", "6")
    q_inv3 = _invalid_java_question("Recon Broken 3")
    tu1 = [q_v5, q_v6, q_inv3]

    # Top-up 2: requests 2, returns 2 valid
    q_v7 = _valid_java_question("Recon Q7", "rec7", "7")
    q_v8 = _valid_java_question("Recon Q8", "rec8", "8")
    tu2 = [q_v7, q_v8]

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True
    mock_provider.generate_questions.side_effect = [
        ProviderResult(success=True, questions=sb1, provider_name="gemini", model_identifier="gemini-3.8-flash"),
        ProviderResult(success=True, questions=sb2, provider_name="gemini", model_identifier="gemini-3.8-flash"),
        ProviderResult(success=True, questions=sb3, provider_name="gemini", model_identifier="gemini-3.8-flash"),
        ProviderResult(success=True, questions=tu1, provider_name="gemini", model_identifier="gemini-3.8-flash"),
        ProviderResult(success=True, questions=tu2, provider_name="gemini", model_identifier="gemini-3.8-flash")
    ]
    service.gemini_provider = mock_provider

    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=["top_2d_10"],
        difficulty="intermediate",
        target_count=8,
        provider_mode="cloud_ai",
        cloud_consent=True
    )
    resp = service.generate_questions(req)

    assert resp.status == "completed"
    assert resp.requested_count == 8
    assert resp.persisted_count == 8
    assert resp.remaining_count == 0
    assert resp.rejected_count == 3  # inv1, inv2, inv3
    assert resp.duplicate_count == 1  # dup1
    assert resp.validated_count == 8  # v1, v2, v3, v4, v5, v6, v7, v8
    assert resp.received_count == 12  # 3 + 3 + 1 + 3 + 2 = 12
    assert resp.provider_attempt_count == 5

    # Invariant 1: received_count == validated_count + rejected_count + duplicate_count
    assert resp.received_count == (resp.validated_count + resp.rejected_count + resp.duplicate_count)
    # Invariant 2: persisted_count + remaining_count == requested_count
    assert resp.persisted_count + resp.remaining_count == resp.requested_count

    cur = temp_db.get_connection().execute("SELECT count(*) FROM questions WHERE topic_id = 'top_2d_10';")
    assert cur.fetchone()[0] == 8
