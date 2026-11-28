import json
import time
import pytest
from pathlib import Path
from unittest.mock import MagicMock, patch
from fastapi.testclient import TestClient

from app.database.connection import Database
from app.services.keychain import KeychainService
from app.services.cancellation import cancellation_manager
from app.services.idempotency import (
    idempotency_manager,
    IdempotencyConflictError,
    IdempotencyParameterMismatchError
)
from app.services.providers.base import ProviderResult
from app.services.question_generation import (
    QuestionGenerationService,
    QuestionGenerationRequest,
    QuestionGenerationResponse,
    GenerationCancelledError,
    GenerationTimeoutError
)


def seed_test_topic(db: Database, subject_id: str, topic_id: str, title: str) -> str:
    conn = db.get_connection()
    conn.execute(
        """
        INSERT OR REPLACE INTO topics (id, subject_id, title, learning_status, sort_order, created_at)
        VALUES (?, ?, ?, 'not_started', 1, '2026-11-07T00:00:00Z');
        """,
        (topic_id, subject_id, title)
    )
    conn.commit()
    return topic_id


def seed_test_document(db: Database, doc_id: str, subject_id: str, filename: str) -> None:
    conn = db.get_connection()
    conn.execute(
        """
        INSERT OR REPLACE INTO documents (id, subject_id, filename, file_path, mime_type, file_size_bytes, page_count, extracted_text, created_at)
        VALUES (?, ?, ?, ?, 'application/pdf', 2048, 2, 'Sample extracted text', '2026-11-07T00:00:00Z');
        """,
        (doc_id, subject_id, filename, f"/materials/{filename}")
    )
    conn.execute(
        """
        INSERT OR REPLACE INTO document_chunks (id, document_id, chunk_index, page_number, content, token_count, created_at)
        VALUES (?, ?, 1, 1, 'Binary search algorithms and array structures for practice testing.', 50, '2026-11-07T00:00:00Z');
        """,
        (f"chk_{doc_id}", doc_id)
    )
    conn.commit()


def link_doc_topic(db: Database, doc_id: str, topic_id: str) -> None:
    conn = db.get_connection()
    conn.execute(
        """
        INSERT OR REPLACE INTO document_topic_links (document_id, topic_id, relevance_score, source_snippet, source_pages)
        VALUES (?, ?, 1.0, 'Binary search algorithms and array structures', '[1]');
        """,
        (doc_id, topic_id)
    )
    conn.commit()


def make_mock_questions(count: int, prefix: str = "q") -> list[dict]:
    return [
        {
            "id": f"{prefix}_{i}",
            "title": f"Practice Question {prefix} {i}",
            "problem_statement": f"Implement problem {i} in Java.",
            "type": "coding",
            "difficulty": "intermediate",
            "starter_code": "class Solution { public int solve() { return 0; } }",
            "reference_solution": "class Solution { public int solve() { return 42; } }",
            "test_cases": [{"input": "0", "expected_output": "42"}]
        }
        for i in range(1, count + 1)
    ]


@pytest.fixture(autouse=True)
def clean_managers():
    cancellation_manager.reset()
    idempotency_manager.reset()
    yield
    cancellation_manager.reset()
    idempotency_manager.reset()


# =============================================================================
# 1. Cooperative Backend Generation Cancellation Tests
# =============================================================================

def test_cancellation_before_sub_batch_dispatched(temp_db: Database):
    """
    Test 1: If cancellation is requested before the sub-batch loop begins,
    0 provider calls are made, 0 questions are persisted, and GenerationCancelledError is raised.
    """
    topic_id = seed_test_topic(temp_db, "ips", "top-cancel-1", "Array Basics")
    seed_test_document(temp_db, "doc-c1", "ips", "arrays.pdf")
    link_doc_topic(temp_db, "doc-c1", "top-cancel-1")

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True

    cancellation_manager.request_cancellation("req-cancel-pre")

    conn = temp_db.get_connection()
    initial_count = conn.execute("SELECT COUNT(*) FROM questions;").fetchone()[0]

    svc = QuestionGenerationService(database=temp_db, gemini_provider=mock_provider)
    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=[topic_id],
        target_count=3,
        provider_mode="cloud_ai",
        cloud_consent=True,
        client_request_id="req-cancel-pre"
    )

    with pytest.raises(GenerationCancelledError) as exc_info:
        svc.generate_questions(req)

    assert "cancelled by student" in str(exc_info.value)
    assert mock_provider.generate_questions.call_count == 0

    after_count = conn.execute("SELECT COUNT(*) FROM questions;").fetchone()[0]
    assert after_count == initial_count


def test_cancellation_between_sub_batches(temp_db: Database, monkeypatch: pytest.MonkeyPatch):
    """
    Test 2: Request 6 questions (2 chunks of 3).
    When cancellation arrives after sub-batch 1 completes, sub-batch 2 is NOT called.
    Sub-batch 1 questions remain committed in SQLite, and response reports partial success with cancelled=True.
    """
    topic_id = seed_test_topic(temp_db, "ips", "top-cancel-2", "Array Searching")
    seed_test_document(temp_db, "doc-c2", "ips", "arrays.pdf")
    link_doc_topic(temp_db, "doc-c2", "top-cancel-2")

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True
    mock_provider.generate_questions.return_value = ProviderResult(
        success=True,
        questions=make_mock_questions(3, prefix="b1"),
        provider_name="gemini",
        model_identifier="gemini-3.8-flash",
        origin="cloud_ai",
        prompt_tokens=100,
        completion_tokens=150,
        http_status=200
    )

    svc = QuestionGenerationService(database=temp_db, gemini_provider=mock_provider)

    # Cancel right after sub-batch 1 is persisted
    orig_persist = svc._persist_sub_batch_questions
    def mock_persist(*args, **kwargs):
        res = orig_persist(*args, **kwargs)
        cancellation_manager.request_cancellation("req-cancel-between")
        return res

    monkeypatch.setattr(svc, "_persist_sub_batch_questions", mock_persist)

    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=[topic_id],
        target_count=6,
        provider_mode="cloud_ai",
        cloud_consent=True,
        client_request_id="req-cancel-between"
    )

    resp = svc.generate_questions(req)

    # Sub-batch 2 was never dispatched to provider
    assert mock_provider.generate_questions.call_count == 1
    assert resp.is_partial is True
    assert resp.cancelled is True
    assert resp.successful_count == 3
    assert resp.failed_count == 3
    assert "cancelled by student" in (resp.error_message or "")

    conn = temp_db.get_connection()
    saved = conn.execute("SELECT COUNT(*) FROM questions WHERE question_bank_id = ?;", (resp.question_bank_id,)).fetchone()[0]
    assert saved == 3


def test_cancellation_in_flight_discards_uncommitted_questions(temp_db: Database):
    """
    Test 3: Cancellation arrives while provider HTTP request is in-flight.
    Upon HTTP return, checkpoint discards uncommitted questions without persisting.
    Because 0 questions were persisted, GenerationCancelledError is raised.
    """
    topic_id = seed_test_topic(temp_db, "ips", "top-cancel-3", "Sorting")
    seed_test_document(temp_db, "doc-c3", "ips", "sorting.pdf")
    link_doc_topic(temp_db, "doc-c3", "top-cancel-3")

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True

    def mock_in_flight(*args, **kwargs):
        # Student clicked Cancel while HTTP request was on the wire
        cancellation_manager.request_cancellation("req-cancel-inflight")
        return ProviderResult(
            success=True,
            questions=make_mock_questions(3, prefix="inflight"),
            provider_name="gemini",
            model_identifier="gemini-3.8-flash",
            origin="cloud_ai",
            prompt_tokens=100,
            completion_tokens=150,
            http_status=200
        )

    mock_provider.generate_questions.side_effect = mock_in_flight

    conn = temp_db.get_connection()
    initial_count = conn.execute("SELECT COUNT(*) FROM questions;").fetchone()[0]

    svc = QuestionGenerationService(database=temp_db, gemini_provider=mock_provider)
    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=[topic_id],
        target_count=3,
        provider_mode="cloud_ai",
        cloud_consent=True,
        client_request_id="req-cancel-inflight"
    )

    with pytest.raises(GenerationCancelledError) as exc_info:
        svc.generate_questions(req)

    assert "Uncommitted questions discarded" in str(exc_info.value)

    after_count = conn.execute("SELECT COUNT(*) FROM questions;").fetchone()[0]
    assert after_count == initial_count


def test_cancellation_endpoint_and_cleanup(client: TestClient):
    """
    Test 4: POST /api/v1/questions/cancel endpoint records cancellation in CancellationManager,
    and returns HTTP 200 safely for existing and non-existent IDs.
    """
    res = client.post("/api/v1/questions/cancel", json={"client_request_id": "req-api-cancel-123"})
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "cancellation_requested"
    assert data["client_request_id"] == "req-api-cancel-123"

    assert cancellation_manager.is_cancelled("req-api-cancel-123") is True

    # Unknown ID also returns 200 safely
    res2 = client.post("/api/v1/questions/cancel", json={"client_request_id": "req-random-unknown"})
    assert res2.status_code == 200
    assert res2.json()["status"] == "cancellation_requested"


# =============================================================================
# 2. Cumulative Generation Deadline Tests (180s Default)
# =============================================================================

def test_total_generation_deadline_aborts_subsequent_sub_batches(temp_db: Database, monkeypatch: pytest.MonkeyPatch):
    """
    Test 5: Target 6 questions (2 chunks of 3).
    Sub-batch 1 completes, but elapsed time exceeds total deadline (e.g. 175s elapsed of 180s deadline).
    Sub-batch 2 is aborted; sub-batch 1 questions are preserved and returned with is_partial=True.
    """
    topic_id = seed_test_topic(temp_db, "ips", "top-deadline-1", "Linked Lists")
    seed_test_document(temp_db, "doc-d1", "ips", "lists.pdf")
    link_doc_topic(temp_db, "doc-d1", "top-deadline-1")

    monkeypatch.setenv("PRACTICEGO_TOTAL_GENERATION_DEADLINE_SEC", "180.0")

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True
    mock_provider.generate_questions.return_value = ProviderResult(
        success=True,
        questions=make_mock_questions(3, prefix="d1"),
        provider_name="gemini",
        model_identifier="gemini-3.8-flash",
        origin="cloud_ai",
        prompt_tokens=100,
        completion_tokens=150,
        http_status=200
    )

    # Simulate time advancing: call 0: start, call 1: after chunk 1, subsequent: > 175s
    times = [0.0, 5.0, 175.0, 176.0, 177.0, 178.0]
    time_iter = iter(times)

    def mock_perf():
        try:
            return next(time_iter)
        except StopIteration:
            return 178.0

    monkeypatch.setattr("time.perf_counter", mock_perf)

    svc = QuestionGenerationService(database=temp_db, gemini_provider=mock_provider)
    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=[topic_id],
        target_count=6,
        provider_mode="cloud_ai",
        cloud_consent=True
    )

    resp = svc.generate_questions(req)

    # Sub-batch 2 aborted because remaining budget (180 - 175 = 5s) <= 10.0s
    assert mock_provider.generate_questions.call_count == 1
    assert resp.is_partial is True
    assert resp.successful_count == 3
    assert resp.failed_count == 3
    assert "Total generation deadline exceeded (180s)" in (resp.error_message or "")


def test_total_generation_deadline_exceeded_on_first_sub_batch_raises_504(client: TestClient, temp_db: Database, monkeypatch: pytest.MonkeyPatch):
    """
    Test 6: When sub-batch 1 provider call times out and 0 questions are persisted,
    GenerationTimeoutError is raised and mapped to HTTP 504.
    """
    topic_id = seed_test_topic(temp_db, "ips", "top-deadline-2", "Binary Trees")
    seed_test_document(temp_db, "doc-d2", "ips", "trees.pdf")
    link_doc_topic(temp_db, "doc-d2", "top-deadline-2")

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True
    mock_provider.generate_questions.return_value = ProviderResult(
        success=False,
        provider_name="gemini",
        model_identifier="gemini-3.8-flash",
        origin="cloud_ai",
        http_status=504,
        is_timeout=True,
        error_message="Gemini API generation timed out after 120s."
    )

    svc = QuestionGenerationService(database=temp_db, gemini_provider=mock_provider)
    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=[topic_id],
        target_count=3,
        provider_mode="cloud_ai",
        cloud_consent=True
    )

    with pytest.raises(GenerationTimeoutError) as exc_info:
        svc.generate_questions(req)

    assert "timed out" in str(exc_info.value).lower()

    # Verify HTTP 504 status code via client fixture
    monkeypatch.setattr(
        "app.routers.questions.QuestionGenerationService",
        lambda database: QuestionGenerationService(database=temp_db, gemini_provider=mock_provider)
    )
    res = client.post("/api/v1/questions/generate", json=req.model_dump())
    assert res.status_code == 504
    assert "timed out" in res.json()["detail"].lower()


def test_dynamic_provider_timeout_passed_to_gemini(temp_db: Database, monkeypatch: pytest.MonkeyPatch):
    """
    Test 7: Verifies that sub_batch_timeout dynamically bounds the timeout passed
    to provider.generate_questions based on remaining cumulative budget.
    """
    topic_id = seed_test_topic(temp_db, "ips", "top-timeout-dyn", "Graphs")
    seed_test_document(temp_db, "doc-td", "ips", "graphs.pdf")
    link_doc_topic(temp_db, "doc-td", "top-timeout-dyn")

    monkeypatch.setenv("PRACTICEGO_TOTAL_GENERATION_DEADLINE_SEC", "180.0")

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True
    mock_provider.generate_questions.return_value = ProviderResult(
        success=True,
        questions=make_mock_questions(3, prefix="dyn"),
        provider_name="gemini",
        model_identifier="gemini-3.8-flash",
        origin="cloud_ai",
        prompt_tokens=100,
        completion_tokens=150,
        http_status=200
    )

    # Simulate elapsed time = 100.0s at provider call (remaining budget = 80.0s -> dynamic timeout = 78.0s)
    times = [0.0, 100.0, 105.0]
    time_iter = iter(times)
    monkeypatch.setattr("time.perf_counter", lambda: next(time_iter, 105.0))

    svc = QuestionGenerationService(database=temp_db, gemini_provider=mock_provider)
    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=[topic_id],
        target_count=3,
        provider_mode="cloud_ai",
        cloud_consent=True
    )

    svc.generate_questions(req)

    assert mock_provider.generate_questions.call_count == 1
    call_kwargs = mock_provider.generate_questions.call_args[1]
    assert "timeout_sec" in call_kwargs
    assert call_kwargs["timeout_sec"] == 78.0


# =============================================================================
# 3. Reliable Generation Idempotency Tests (Zero Schema Migrations)
# =============================================================================

def test_idempotency_returns_cached_questions_without_provider_call(temp_db: Database):
    """
    Test 8: Sending the same idempotency_key twice:
    - First call generates questions and persists them in question_banks table.
    - Second call returns exact same questions from cache with 0 provider calls.
    """
    topic_id = seed_test_topic(temp_db, "ips", "top-idemp-1", "Dynamic Programming")
    seed_test_document(temp_db, "doc-id1", "ips", "dp.pdf")
    link_doc_topic(temp_db, "doc-id1", "top-idemp-1")

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True
    mock_provider.generate_questions.return_value = ProviderResult(
        success=True,
        questions=make_mock_questions(3, prefix="dp"),
        provider_name="gemini",
        model_identifier="gemini-3.8-flash",
        origin="cloud_ai",
        prompt_tokens=100,
        completion_tokens=150,
        http_status=200
    )

    svc = QuestionGenerationService(database=temp_db, gemini_provider=mock_provider)
    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=[topic_id],
        target_count=3,
        provider_mode="cloud_ai",
        cloud_consent=True,
        idempotency_key="idemp-key-dp-1"
    )

    # First call
    resp1 = svc.generate_questions(req)
    assert mock_provider.generate_questions.call_count == 1
    assert resp1.total_generated == 3
    assert resp1.question_bank_id == "qb_idemp-key-dp-1"

    # Second call with identical key and parameters
    resp2 = svc.generate_questions(req)
    # Crucial: Provider must NOT have been called again
    assert mock_provider.generate_questions.call_count == 1
    assert resp2.total_generated == 3
    assert resp2.question_bank_id == resp1.question_bank_id
    assert [q.title for q in resp2.questions] == [q.title for q in resp1.questions]


def test_idempotency_does_not_consume_quota_on_cache_hit(temp_db: Database):
    """
    Test 9: Verifies that an idempotent cache hit does not consume any daily quota.
    """
    topic_id = seed_test_topic(temp_db, "ips", "top-idemp-quota", "Greedy Algorithms")
    seed_test_document(temp_db, "doc-iq", "ips", "greedy.pdf")
    link_doc_topic(temp_db, "doc-iq", "top-idemp-quota")

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True
    mock_provider.generate_questions.return_value = ProviderResult(
        success=True,
        questions=make_mock_questions(3, prefix="greedy"),
        provider_name="gemini",
        model_identifier="gemini-3.8-flash",
        origin="cloud_ai",
        prompt_tokens=100,
        completion_tokens=150,
        http_status=200
    )

    svc = QuestionGenerationService(database=temp_db, gemini_provider=mock_provider)
    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=[topic_id],
        target_count=3,
        provider_mode="cloud_ai",
        cloud_consent=True,
        idempotency_key="idemp-key-quota-1"
    )

    resp1 = svc.generate_questions(req)
    quota_after_first = svc.ledger_repo.get_today_usage("gemini-3.8-flash")
    calls_after_first = quota_after_first["requests_used_today"]

    # Second call
    resp2 = svc.generate_questions(req)
    quota_after_second = svc.ledger_repo.get_today_usage("gemini-3.8-flash")
    calls_after_second = quota_after_second["requests_used_today"]

    assert calls_after_first == calls_after_second, "Defect: Idempotent request consumed daily quota!"


def test_idempotency_parameter_mismatch_rejected_with_422(client: TestClient, temp_db: Database, monkeypatch: pytest.MonkeyPatch):
    """
    Test 10: Using the same idempotency_key with different parameters (e.g. difficulty changed)
    raises IdempotencyParameterMismatchError (HTTP 422).
    """
    topic_id = seed_test_topic(temp_db, "ips", "top-idemp-diff", "Backtracking")
    seed_test_document(temp_db, "doc-id3", "ips", "backtracking.pdf")
    link_doc_topic(temp_db, "doc-id3", "top-idemp-diff")

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True
    mock_provider.generate_questions.return_value = ProviderResult(
        success=True,
        questions=make_mock_questions(3, prefix="bt"),
        provider_name="gemini",
        model_identifier="gemini-3.8-flash",
        origin="cloud_ai",
        prompt_tokens=100,
        completion_tokens=150,
        http_status=200
    )

    svc = QuestionGenerationService(database=temp_db, gemini_provider=mock_provider)
    req1 = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=[topic_id],
        difficulty="intermediate",
        target_count=3,
        provider_mode="cloud_ai",
        cloud_consent=True,
        idempotency_key="idemp-key-diff-1"
    )

    svc.generate_questions(req1)

    # Second call with DIFFERENT difficulty
    req2 = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=[topic_id],
        difficulty="advanced",
        target_count=3,
        provider_mode="cloud_ai",
        cloud_consent=True,
        idempotency_key="idemp-key-diff-1"
    )

    with pytest.raises(IdempotencyParameterMismatchError) as exc_info:
        svc.generate_questions(req2)

    assert "Idempotency key collision: request parameters differ" in str(exc_info.value)

    # Verify HTTP 422 via client fixture
    monkeypatch.setattr(
        "app.routers.questions.QuestionGenerationService",
        lambda database: QuestionGenerationService(database=temp_db, gemini_provider=mock_provider)
    )
    res = client.post("/api/v1/questions/generate", json=req2.model_dump())
    assert res.status_code == 422
    assert "differ from original request" in res.json()["detail"]


def test_idempotency_concurrent_request_rejected_with_409(client: TestClient, temp_db: Database, monkeypatch: pytest.MonkeyPatch):
    """
    Test 11: Attempting a second request while one is already in-progress with the same key
    raises IdempotencyConflictError (HTTP 409).
    """
    # Simulate an active in-progress lock in idempotency_manager
    idempotency_manager.check_and_start("idemp-concurrent-key", "fingerprint123", database=temp_db)

    # Second call with same key
    with pytest.raises(IdempotencyConflictError) as exc_info:
        idempotency_manager.check_and_start("idemp-concurrent-key", "fingerprint123", database=temp_db)

    assert "currently in progress" in str(exc_info.value)

    # Verify HTTP 409 via router
    topic_id = seed_test_topic(temp_db, "ips", "top-conc", "Concurrency")
    seed_test_document(temp_db, "doc-conc", "ips", "concurrency.pdf")
    link_doc_topic(temp_db, "doc-conc", "top-conc")

    payload = {
        "subject_id": "ips",
        "topic_ids": [topic_id],
        "difficulty": "intermediate",
        "target_count": 3,
        "provider_mode": "cloud_ai",
        "cloud_consent": True,
        "idempotency_key": "idemp-concurrent-key"
    }
    res = client.post("/api/v1/questions/generate", json=payload)
    assert res.status_code == 409
    assert "currently in progress" in res.json()["detail"]


# =============================================================================
# 4. Complete Keychain Isolation Verification
# =============================================================================

def test_keychain_isolation_blocks_read_write_delete(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """
    Test 12: Verifies that PRACTICEGO_ISOLATED_CREDENTIALS=1 alone blocks
    store_api_key, retrieve_api_key, and delete_api_key from executing
    any live /usr/bin/security subprocess commands.
    """
    test_keychain = KeychainService()
    test_keychain.vault_file = tmp_path / ".vault"

    monkeypatch.setenv("PRACTICEGO_ISOLATED_CREDENTIALS", "1")
    monkeypatch.delenv("PRACTICEGO_DISABLE_KEYCHAIN_WRITE", raising=False)

    with patch("subprocess.run") as mock_subproc:
        # 1. Store
        test_keychain.store_api_key("IsoSecretKeyTest123")
        assert mock_subproc.call_count == 0, "Security violation: store_api_key called subprocess!"
        assert test_keychain.vault_file.exists()

        # 2. Retrieve (with vault removed, keychain query must be skipped)
        test_keychain.vault_file.unlink()
        val = test_keychain.retrieve_api_key()
        assert val is None
        assert mock_subproc.call_count == 0, "Security violation: retrieve_api_key called subprocess!"

        # 3. Delete
        test_keychain.vault_file.write_text("IsoSecretKeyTest123", encoding="utf-8")
        test_keychain.delete_api_key()
        assert mock_subproc.call_count == 0, "Security violation: delete_api_key called subprocess!"
        assert not test_keychain.vault_file.exists()
