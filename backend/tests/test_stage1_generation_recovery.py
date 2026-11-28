import json
import pytest
from unittest.mock import MagicMock, patch
import httpx
from fastapi.testclient import TestClient

from app.database.connection import Database
from app.services.providers.base import ProviderResult
from app.services.providers.gemini_provider import GeminiProvider
from app.services.question_generation import (
    QuestionGenerationService,
    QuestionGenerationRequest,
    QuestionGenerationResponse,
    QuotaExceededError,
    GenerationTimeoutError,
    ServiceUnavailableError,
    ProviderConfigurationError,
    InsufficientApprovedSourceMaterialError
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
    conn.commit()

# =============================================================================
# 1. Gemini Provider Timeout & Retry Isolation Tests
# =============================================================================

def test_gemini_provider_default_timeout():
    """Verify GeminiProvider defaults to 120.0s timeout."""
    provider = GeminiProvider()
    assert provider.timeout_sec == 120.0

@patch("httpx.Client.post")
@patch("app.services.keychain.keychain_service.get_active_credential")
def test_gemini_provider_429_no_retry(mock_cred, mock_post):
    """Verify 429 quota exhaustion aborts immediately without retry loops."""
    mock_cred.return_value = ("test-key", "keychain")
    mock_resp = MagicMock()
    mock_resp.status_code = 429
    mock_resp.text = json.dumps({"error": {"message": "Resource has been exhausted (e.g. check quota)."}})
    mock_post.return_value = mock_resp

    provider = GeminiProvider()
    res = provider.generate_questions("ips", "Arrays", "Sample text", "intermediate", ["coding"], 3)
    
    assert res.success is False
    assert res.http_status == 429
    assert res.is_quota_error is True
    # Crucial: Must only call post ONCE (no retry on 429)
    assert mock_post.call_count == 1

@patch("httpx.Client.post")
@patch("app.services.keychain.keychain_service.get_active_credential")
def test_gemini_provider_read_timeout_no_retry(mock_cred, mock_post):
    """Verify httpx.ReadTimeout returns 504 and code='GENERATION_TIMEOUT' without retry."""
    mock_cred.return_value = ("test-key", "keychain")
    mock_post.side_effect = httpx.ReadTimeout("Read timed out after 120s")

    provider = GeminiProvider()
    res = provider.generate_questions("ips", "Arrays", "Sample text", "intermediate", ["coding"], 3)

    assert res.success is False
    assert res.http_status == 504
    assert res.is_timeout is True
    assert res.code == "GENERATION_TIMEOUT"
    # Crucial: Must only call post ONCE on ReadTimeout (do not retry ambiguous generation)
    assert mock_post.call_count == 1

@patch("httpx.Client.post")
@patch("app.services.keychain.keychain_service.get_active_credential")
def test_gemini_provider_connect_timeout(mock_cred, mock_post):
    """Verify httpx.ConnectTimeout returns 504 and code='NETWORK_UNAVAILABLE'."""
    mock_cred.return_value = ("test-key", "keychain")
    mock_post.side_effect = httpx.ConnectTimeout("Connection timed out")

    provider = GeminiProvider()
    res = provider.generate_questions("ips", "Arrays", "Sample text", "intermediate", ["coding"], 3)

    assert res.success is False
    assert res.http_status == 504
    assert res.is_timeout is True
    assert res.is_offline is True
    assert res.code == "NETWORK_UNAVAILABLE"

# =============================================================================
# 2. Sub-batch Chunking & Multi-call Execution Tests
# =============================================================================

def test_sub_batch_chunking_small_and_large(temp_db: Database):
    """Verifies target_count <= 4 uses single call; target_count > 4 chunks into 3s."""
    topic_id = seed_test_topic(temp_db, "ips", "top-1", "Array Algorithms")
    doc_id = "doc-1"
    seed_test_document(temp_db, doc_id, "ips", "arrays.pdf")

    conn = temp_db.get_connection()
    conn.execute(
        """
        INSERT INTO document_chunks (id, document_id, chunk_index, page_number, content, token_count, created_at)
        VALUES ('chk-1', 'doc-1', 1, 1, 'Binary search runs in logarithmic O(log N) time on sorted arrays.', 50, '2026-11-07T00:00:00Z');
        """
    )
    conn.execute(
        """
        INSERT INTO document_topic_links (document_id, topic_id, relevance_score, source_snippet, source_pages)
        VALUES ('doc-1', 'top-1', 1.0, 'Binary search runs in logarithmic time', '[1]');
        """
    )
    conn.commit()

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True

    def _mock_gen(**kwargs):
        cnt = kwargs.get("count", 1)
        sub_idx = kwargs.get("sub_batch_index", 1)
        return ProviderResult(
            success=True,
            questions=[{
                "id": f"q_{sub_idx}_{i}",
                "title": f"Binary Search Practice {sub_idx}_{i}",
                "problem_statement": f"Implement binary search in Java {sub_idx}_{i}.",
                "type": "coding",
                "difficulty": "intermediate",
                "starter_code": "class Solution { public int search(int[] nums, int target) { return -1; } }",
                "reference_solution": "class Solution { public int search(int[] nums, int target) { return 0; } }",
                "test_cases": [{"input": "[1,2,3], 2", "expected_output": "1"}]
            } for i in range(cnt)],
            provider_name="gemini",
            model_identifier="gemini-3.8-flash",
            origin="cloud_ai",
            prompt_tokens=100,
            completion_tokens=150,
            http_status=200
        )

    mock_provider.generate_questions.side_effect = _mock_gen

    svc = QuestionGenerationService(database=temp_db, gemini_provider=mock_provider)

    # Test target_count = 3 (<= 4 -> single call of 3)
    req3 = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=[topic_id],
        difficulty="intermediate",
        target_count=3,
        provider_mode="cloud_ai",
        cloud_consent=True
    )
    svc.generate_questions(req3)
    assert mock_provider.generate_questions.call_count == 1
    call_args_3 = mock_provider.generate_questions.call_args[1]
    assert call_args_3["count"] == 3

    mock_provider.generate_questions.reset_mock()

    # Test target_count = 8 (> 4 -> chunked into 3, 3, 2)
    req8 = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=[topic_id],
        difficulty="intermediate",
        target_count=8,
        provider_mode="cloud_ai",
        cloud_consent=True
    )
    svc.generate_questions(req8)
    assert mock_provider.generate_questions.call_count == 3
    counts = [c[1]["count"] for c in mock_provider.generate_questions.call_args_list]
    assert counts == [3, 3, 2]

# =============================================================================
# 3. Sub-batch Persistence & Partial Success Recovery
# =============================================================================

def test_sub_batch_partial_success_persistence(temp_db: Database):
    """
    Simulates a multi-batch generation (target 8):
    - Sub-batch 1 (count 3) succeeds.
    - Sub-batch 2 (count 3) fails with 504 Timeout.
    Verifies that:
    - Sub-batch 1 questions are persisted in SQLite.
    - Response returns is_partial=True with successful_count=1 (mock generated 1 question) and failed_count=7.
    - No exception is thrown out of generate_questions.
    """
    topic_id = seed_test_topic(temp_db, "ips", "top-partial-1", "Array Operations")
    seed_test_document(temp_db, "doc-p1", "ips", "arrays.pdf")

    conn = temp_db.get_connection()
    conn.execute(
        """
        INSERT INTO document_chunks (id, document_id, chunk_index, page_number, content, token_count, created_at)
        VALUES ('chk-p1', 'doc-p1', 1, 1, 'Array indexing in Java starts at zero and provides O(1) random access.', 50, '2026-11-07T00:00:00Z');
        """
    )
    conn.execute(
        """
        INSERT INTO document_topic_links (document_id, topic_id, relevance_score, source_snippet, source_pages)
        VALUES ('doc-p1', 'top-partial-1', 1.0, 'Array indexing in Java', '[1]');
        """
    )
    conn.commit()

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True

    chunk1_result = ProviderResult(
        success=True,
        questions=[
            {
                "id": "q-success-1",
                "title": "Array Indexing Q1",
                "problem_statement": "Write Java method to get element.",
                "type": "coding",
                "difficulty": "intermediate",
                "starter_code": "class Solution { public int get(int[] arr, int i) { return 0; } }",
                "reference_solution": "class Solution { public int get(int[] arr, int i) { return arr[i]; } }",
                "test_cases": [{"input": "[10,20], 0", "expected_output": "10"}]
            }
        ],
        provider_name="gemini",
        model_identifier="gemini-3.8-flash",
        origin="cloud_ai",
        prompt_tokens=80,
        completion_tokens=100,
        http_status=200
    )

    chunk2_result = ProviderResult(
        success=False,
        provider_name="gemini",
        model_identifier="gemini-3.8-flash",
        origin="cloud_ai",
        http_status=504,
        error_message="Gemini API generation timed out after 120s.",
        is_timeout=True,
        code="GENERATION_TIMEOUT"
    )

    mock_provider.generate_questions.side_effect = [chunk1_result, chunk2_result]

    svc = QuestionGenerationService(database=temp_db, gemini_provider=mock_provider)

    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=[topic_id],
        difficulty="intermediate",
        target_count=8,
        provider_mode="cloud_ai",
        cloud_consent=True
    )

    response = svc.generate_questions(req)

    assert response.is_partial is True
    assert response.requested_count == 8
    assert response.successful_count == 1
    assert response.failed_count == 7
    assert response.total_generated == 1
    assert "timed out" in (response.error_message or "").lower()

    # Verify questions are persisted in DB
    q_rows = conn.execute("SELECT id, title, question_bank_id FROM questions WHERE topic_id = ?;", (topic_id,)).fetchall()
    assert len(q_rows) == 1
    saved_bank_id = q_rows[0][2]

    # Verify bank count matches
    bank_row = conn.execute("SELECT question_count FROM question_banks WHERE id = ?;", (saved_bank_id,)).fetchone()
    assert bank_row[0] == 1

# =============================================================================
# 4. Router HTTP Status Code Mapping Tests
# =============================================================================

def test_router_429_quota_exceeded(client: TestClient, temp_db: Database, monkeypatch: pytest.MonkeyPatch):
    """Verifies QuotaExceededError is mapped to HTTP 429."""
    topic_id = seed_test_topic(temp_db, "ips", "top-q429", "Loops")
    seed_test_document(temp_db, "doc-q429", "ips", "loops.pdf")
    conn = temp_db.get_connection()
    conn.execute(
        "INSERT INTO document_chunks (id, document_id, chunk_index, page_number, content, token_count, created_at) VALUES ('c429', 'doc-q429', 1, 1, 'For loops in Java iterate over ranges.', 50, '2026-11-07T00:00:00Z');"
    )
    conn.execute(
        "INSERT INTO document_topic_links (document_id, topic_id, relevance_score, source_snippet, source_pages) VALUES ('doc-q429', 'top-q429', 1.0, 'For loops', '[1]');"
    )
    conn.commit()

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True
    mock_provider.generate_questions.return_value = ProviderResult(
        success=False,
        provider_name="gemini",
        model_identifier="gemini-3.8-flash",
        origin="cloud_ai",
        http_status=429,
        is_quota_error=True,
        error_message="Resource has been exhausted (quota exceeded)."
    )

    from app.routers import questions as r_q
    monkeypatch.setattr(r_q, "QuestionGenerationService", lambda database: QuestionGenerationService(database=database, gemini_provider=mock_provider))

    resp = client.post("/api/v1/questions/generate", json={
        "subject_id": "ips",
        "topic_ids": [topic_id],
        "difficulty": "intermediate",
        "target_count": 3,
        "provider_mode": "cloud_ai",
        "cloud_consent": True
    })

    assert resp.status_code == 429
    assert "quota" in resp.json()["detail"].lower()

def test_router_504_timeout(client: TestClient, temp_db: Database, monkeypatch: pytest.MonkeyPatch):
    """Verifies GenerationTimeoutError is mapped to HTTP 504."""
    topic_id = seed_test_topic(temp_db, "ips", "top-t504", "Recursion")
    seed_test_document(temp_db, "doc-t504", "ips", "recursion.pdf")
    conn = temp_db.get_connection()
    conn.execute(
        "INSERT INTO document_chunks (id, document_id, chunk_index, page_number, content, token_count, created_at) VALUES ('c504', 'doc-t504', 1, 1, 'Recursive functions have base cases and recursive steps.', 50, '2026-11-07T00:00:00Z');"
    )
    conn.execute(
        "INSERT INTO document_topic_links (document_id, topic_id, relevance_score, source_snippet, source_pages) VALUES ('doc-t504', 'top-t504', 1.0, 'Recursion base cases', '[1]');"
    )
    conn.commit()

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True
    mock_provider.generate_questions.return_value = ProviderResult(
        success=False,
        provider_name="gemini",
        model_identifier="gemini-3.8-flash",
        origin="cloud_ai",
        http_status=504,
        is_timeout=True,
        error_message="Gemini API generation timed out after 120s.",
        code="GENERATION_TIMEOUT"
    )

    from app.routers import questions as r_q
    monkeypatch.setattr(r_q, "QuestionGenerationService", lambda database: QuestionGenerationService(database=database, gemini_provider=mock_provider))

    resp = client.post("/api/v1/questions/generate", json={
        "subject_id": "ips",
        "topic_ids": [topic_id],
        "difficulty": "intermediate",
        "target_count": 3,
        "provider_mode": "cloud_ai",
        "cloud_consent": True
    })

    assert resp.status_code == 504
    assert "timed out" in resp.json()["detail"].lower()

def test_router_503_service_unavailable(client: TestClient, temp_db: Database, monkeypatch: pytest.MonkeyPatch):
    """Verifies ServiceUnavailableError is mapped to HTTP 503."""
    topic_id = seed_test_topic(temp_db, "ips", "top-su503", "Trees")
    seed_test_document(temp_db, "doc-su503", "ips", "trees.pdf")
    conn = temp_db.get_connection()
    conn.execute(
        "INSERT INTO document_chunks (id, document_id, chunk_index, page_number, content, token_count, created_at) VALUES ('c503', 'doc-su503', 1, 1, 'Binary search trees maintain sorted keys.', 50, '2026-11-07T00:00:00Z');"
    )
    conn.execute(
        "INSERT INTO document_topic_links (document_id, topic_id, relevance_score, source_snippet, source_pages) VALUES ('doc-su503', 'top-su503', 1.0, 'Binary trees', '[1]');"
    )
    conn.commit()

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True
    mock_provider.generate_questions.return_value = ProviderResult(
        success=False,
        provider_name="gemini",
        model_identifier="gemini-3.8-flash",
        origin="cloud_ai",
        http_status=503,
        error_message="The model is overloaded. Please try again later.",
        code="GEMINI_API_ERROR"
    )

    from app.routers import questions as r_q
    monkeypatch.setattr(r_q, "QuestionGenerationService", lambda database: QuestionGenerationService(database=database, gemini_provider=mock_provider))

    resp = client.post("/api/v1/questions/generate", json={
        "subject_id": "ips",
        "topic_ids": [topic_id],
        "difficulty": "intermediate",
        "target_count": 3,
        "provider_mode": "cloud_ai",
        "cloud_consent": True
    })

    assert resp.status_code == 503

def test_router_422_provider_credential_error(client: TestClient, temp_db: Database, monkeypatch: pytest.MonkeyPatch):
    """
    Verifies ProviderConfigurationError is mapped to HTTP 422 (never 401!).
    401 must never be returned for provider errors to avoid frontend token refresh loops.
    """
    topic_id = seed_test_topic(temp_db, "ips", "top-cred", "Sorting")
    seed_test_document(temp_db, "doc-cred", "ips", "sorting.pdf")
    conn = temp_db.get_connection()
    conn.execute(
        "INSERT INTO document_chunks (id, document_id, chunk_index, page_number, content, token_count, created_at) VALUES ('ccred', 'doc-cred', 1, 1, 'Quick sort sorts in-place.', 50, '2026-11-07T00:00:00Z');"
    )
    conn.execute(
        "INSERT INTO document_topic_links (document_id, topic_id, relevance_score, source_snippet, source_pages) VALUES ('doc-cred', 'top-cred', 1.0, 'Quick sort', '[1]');"
    )
    conn.commit()

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = False

    from app.routers import questions as r_q
    monkeypatch.setattr(r_q, "QuestionGenerationService", lambda database: QuestionGenerationService(database=database, gemini_provider=mock_provider))

    resp = client.post("/api/v1/questions/generate", json={
        "subject_id": "ips",
        "topic_ids": [topic_id],
        "difficulty": "intermediate",
        "target_count": 3,
        "provider_mode": "cloud_ai",
        "cloud_consent": True
    })

    assert resp.status_code == 422
    data = resp.json()
    assert data["detail"]["error_type"] == "provider_credential_error"

# =============================================================================
# 5. Administrative Boilerplate Rejection Tests (Repair E)
# =============================================================================

def test_grounding_rejects_pure_boilerplate(temp_db: Database):
    """
    Verifies that topics whose only text is course administrative boilerplate
    (office hours, grading scheme, course code) are rejected with InsufficientApprovedSourceMaterialError.
    """
    topic_id = seed_test_topic(temp_db, "ips", "top-bp", "CLASS NOTES")
    seed_test_document(temp_db, "doc-bp", "ips", "syllabus_preface.pdf")

    boilerplate_preface = (
        "Course Code: CS 201\n"
        "Instructor: Dr. Alan Turing\n"
        "Office Hours: Monday 2-4 PM\n"
        "Grading Policy: 40% Midterm, 60% Final Exam\n"
        "Attendance: Mandatory for all lectures\n"
        "Textbook: Introduction to Algorithms 4th Edition\n"
    )

    conn = temp_db.get_connection()
    conn.execute(
        """
        INSERT INTO document_chunks (id, document_id, chunk_index, page_number, content, token_count, created_at)
        VALUES ('chk-bp', 'doc-bp', 1, 1, ?, 60, '2026-11-07T00:00:00Z');
        """,
        (boilerplate_preface,)
    )
    conn.execute(
        """
        INSERT INTO document_topic_links (document_id, topic_id, relevance_score, source_snippet, source_pages)
        VALUES ('doc-bp', 'top-bp', 1.0, ?, '[1]');
        """,
        (boilerplate_preface[:80],)
    )
    conn.commit()

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True

    svc = QuestionGenerationService(database=temp_db, gemini_provider=mock_provider)

    req = QuestionGenerationRequest(
        subject_id="ips",
        document_id="doc-bp",
        topic_ids=[topic_id],
        difficulty="intermediate",
        target_count=3,
        provider_mode="cloud_ai",
        cloud_consent=True,
        allow_general_knowledge=False
    )

    with pytest.raises(InsufficientApprovedSourceMaterialError) as exc_info:
        svc.generate_questions(req)

    assert "insufficient_approved_source_material" in str(exc_info.value)
    # Ensure provider was never called with boilerplate
    assert mock_provider.generate_questions.call_count == 0
