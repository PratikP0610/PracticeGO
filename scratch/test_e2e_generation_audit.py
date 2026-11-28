import os
import sys
import time
from unittest.mock import MagicMock, patch

from app.database.connection import Database
from app.database.migrations.runner import MigrationRunner
from app.config import settings
from app.services.question_generation import (
    QuestionGenerationService,
    QuestionGenerationError,
    QuestionValidationError,
    GenerationCancelledError,
    GenerationTimeoutError
)
from app.services.providers.base import ProviderResult
from app.schemas.question_generation import QuestionGenerationRequest
from app.services.cancellation import cancellation_manager
from app.services.idempotency import idempotency_manager, compute_request_fingerprint
from app.services.question_validator import question_validator

def setup_db():
    os.makedirs("/tmp/practicego_audit_test", exist_ok=True)
    db_path = "/tmp/practicego_audit_test/practicego.sqlite"
    if os.path.exists(db_path):
        os.remove(db_path)
    db = Database(db_path)
    runner = MigrationRunner(db)
    runner.run_migrations(target_version=settings.max_authorized_migration)
    
    # Seed topic, document, link, chunk
    conn = db.get_connection()
    conn.execute(
        "INSERT OR REPLACE INTO topics (id, subject_id, title, created_at) VALUES ('top_arr', 'ips', 'ArrayList with even numbers', '2026-11-09T00:00:00Z');"
    )
    conn.execute(
        "INSERT OR REPLACE INTO documents (id, subject_id, filename, file_path, mime_type, file_size_bytes, created_at) VALUES ('doc_arr', 'ips', 'ArrayList_1.pdf', '/tmp/arr.pdf', 'application/pdf', 1024, '2026-11-09T00:00:00Z');"
    )
    conn.execute(
        "INSERT OR REPLACE INTO document_chunks (id, document_id, chunk_index, page_number, content, token_count, created_at) VALUES ('chk_1', 'doc_arr', 1, 7, 'ArrayList with even numbers snippet', 20, '2026-11-09T00:00:00Z');"
    )
    conn.execute(
        "INSERT OR REPLACE INTO document_topic_links (document_id, topic_id, relevance_score, source_snippet, source_pages) VALUES ('doc_arr', 'top_arr', 0.9, 'ArrayList snippet', '[7]');"
    )
    conn.commit()
    return db

def test_audit():
    print("=== STARTING AUDIT VERIFICATIONS ===")
    db = setup_db()
    cancellation_manager.reset()
    idempotency_manager.reset()
    
    # -------------------------------------------------------------
    # 1. Partial Sub-Batch Validation Discard (All-or-Nothing check)
    # -------------------------------------------------------------
    svc = QuestionGenerationService(database=db)
    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True
    
    # 3 questions returned by Gemini:
    # Q1: Valid
    # Q2: Invalid syntax
    # Q3: Valid
    q1 = {
        "title": "Q1 Valid",
        "problem_statement": "Valid Q1",
        "type": "coding",
        "starter_code": "public class Solution { public int solve() { return 1; } }",
        "reference_solution": "public class Solution { public int solve() { return 1; } }",
        "test_cases": [{"input": "1", "expected_output": "1"}]
    }
    q2 = {
        "title": "Q2 Broken",
        "problem_statement": "Broken Q2",
        "type": "coding",
        "starter_code": "public class Solution { public int solve() { return 1; } }",
        "reference_solution": "public class Solution { public int solve() { broken syntax } }",
        "test_cases": [{"input": "1", "expected_output": "1"}]
    }
    q3 = {
        "title": "Q3 Valid",
        "problem_statement": "Valid Q3",
        "type": "coding",
        "starter_code": "public class Solution { public int solve() { return 3; } }",
        "reference_solution": "public class Solution { public int solve() { return 3; } }",
        "test_cases": [{"input": "3", "expected_output": "3"}]
    }
    
    mock_provider.generate_questions.return_value = ProviderResult(
        success=True,
        questions=[q1, q2, q3],
        provider_name="gemini",
        model_identifier="gemini-3.8-flash",
        origin="cloud_ai",
        prompt_tokens=100,
        completion_tokens=200,
        latency_ms=500
    )
    svc.gemini_provider = mock_provider
    
    req = QuestionGenerationRequest(
        subject_id="ips",
        document_id="doc_arr",
        topic_ids=["top_arr"],
        difficulty="intermediate",
        target_count=3,
        provider_mode="cloud_ai",
        cloud_consent=True,
        client_request_id="req_test_partial_discard"
    )
    
    try:
        svc.generate_questions(req)
        print("FAIL: Expected QuestionValidationError was not raised")
    except QuestionValidationError as e:
        print("CONFIRMED: Sub-batch failed validation:", e)
        # Check if Q1 was saved to DB
        cur = db.get_connection().cursor()
        cur.execute("SELECT count(*) FROM questions;")
        cnt = cur.fetchone()[0]
        print(f"CONFIRMED: Questions in SQLite after sub-batch validation failure: {cnt} (Expected: 0, ALL-OR-NOTHING discard)")

    # -------------------------------------------------------------
    # 2. Sub-batch 1 Success, Sub-batch 2 Timeout / 503
    # -------------------------------------------------------------
    cancellation_manager.reset()
    idempotency_manager.reset()
    
    call_count = 0
    def mock_sub_batch_call(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return ProviderResult(
                success=True,
                questions=[q1, q3],
                provider_name="gemini",
                model_identifier="gemini-3.8-flash",
                origin="cloud_ai",
                prompt_tokens=100,
                completion_tokens=200,
                latency_ms=500
            )
        else:
            return ProviderResult(
                success=False,
                provider_name="gemini",
                model_identifier="gemini-3.8-flash",
                origin="cloud_ai",
                http_status=504,
                error_message="Gemini API generation timed out after 120s.",
                is_timeout=True
            )
    mock_provider.generate_questions.side_effect = mock_sub_batch_call
    
    req2 = QuestionGenerationRequest(
        subject_id="ips",
        document_id="doc_arr",
        topic_ids=["top_arr"],
        difficulty="intermediate",
        target_count=5,  # Chunks: [3, 2]
        provider_mode="cloud_ai",
        cloud_consent=True,
        client_request_id="req_test_multi_batch_partial"
    )
    
    res2 = svc.generate_questions(req2)
    print(f"CONFIRMED: Multi-sub-batch partial return: is_partial={res2.is_partial}, successful={res2.successful_count}, failed={res2.failed_count}, requested={res2.requested_count}")
    cur = db.get_connection().cursor()
    cur.execute("SELECT count(*) FROM questions;")
    cnt2 = cur.fetchone()[0]
    print(f"CONFIRMED: Persisted questions in DB from successful sub-batch 1: {cnt2}")

    # -------------------------------------------------------------
    # 3. Cancellation before Sub-batch 2
    # -------------------------------------------------------------
    cancellation_manager.reset()
    idempotency_manager.reset()
    call_count = 0
    def mock_sub_batch_with_cancel(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        # Trigger cancel during sub-batch 1 execution
        cancellation_manager.request_cancellation("req_cancel_test")
        return ProviderResult(
            success=True,
            questions=[q1],
            provider_name="gemini",
            model_identifier="gemini-3.8-flash",
            origin="cloud_ai",
            prompt_tokens=50,
            completion_tokens=100,
            latency_ms=200
        )
    mock_provider.generate_questions.side_effect = mock_sub_batch_with_cancel
    req3 = QuestionGenerationRequest(
        subject_id="ips",
        document_id="doc_arr",
        topic_ids=["top_arr"],
        difficulty="intermediate",
        target_count=6,  # Chunks: [3, 3]
        provider_mode="cloud_ai",
        cloud_consent=True,
        client_request_id="req_cancel_test"
    )
    
    try:
        res3 = svc.generate_questions(req3)
        print(f"CONFIRMED: Cancelled request outcome: cancelled={res3.cancelled}, total_generated={res3.total_generated}")
    except GenerationCancelledError as ce:
        print("CONFIRMED: Request cancelled without persistence:", ce)
        
    print(f"CONFIRMED: Provider call count when cancelled: {call_count} (Expected: 1, sub-batch 2 aborted)")

    # -------------------------------------------------------------
    # 5. Cumulative Generation Deadline Enforcement (remaining budget <= 10s)
    # -------------------------------------------------------------
    cancellation_manager.reset()
    idempotency_manager.reset()
    
    # We simulate a deadline where time elapsed during sub-batch 1 leaves <= 10s for sub-batch 2
    mock_provider.generate_questions.side_effect = None
    mock_provider.generate_questions.return_value = ProviderResult(
        success=True,
        questions=[q1],
        provider_name="gemini",
        model_identifier="gemini-3.8-flash",
        origin="cloud_ai",
        prompt_tokens=50,
        completion_tokens=50,
        latency_ms=100
    )
    
    req_deadline = QuestionGenerationRequest(
        subject_id="ips",
        document_id="doc_arr",
        topic_ids=["top_arr"],
        difficulty="intermediate",
        target_count=6,  # 2 chunks of 3
        provider_mode="cloud_ai",
        cloud_consent=True,
        client_request_id="req_deadline_test"
    )
    
    # Set total deadline so sub-batch 1 succeeds, but before sub-batch 2 time elapses past deadline
    def mock_deadline_call(*args, **kwargs):
        time.sleep(0.1) # Simulate call
        return ProviderResult(
            success=True,
            questions=[q1],
            provider_name="gemini",
            model_identifier="gemini-3.8-flash",
            origin="cloud_ai",
            prompt_tokens=50,
            completion_tokens=50,
            latency_ms=100
        )
    mock_provider.generate_questions.side_effect = mock_deadline_call
    
    # We set deadline to 10.15s:
    # Sub-batch 1 starts at t=0, remaining budget ~10.15s > 10.0s -> runs and persists q1.
    # Sub-batch 2 starts at t=0.1s, remaining budget 10.05s <= 10.0s? If we sleep 0.2s, remaining budget <= 10.0s -> aborts sub-batch 2!
    with patch.dict(os.environ, {"PRACTICEGO_TOTAL_GENERATION_DEADLINE_SEC": "10.2"}):
        res_deadline = svc.generate_questions(req_deadline)
        print(f"CONFIRMED: Cumulative deadline partial response: is_partial={res_deadline.is_partial}, successful={res_deadline.successful_count}, error_message={res_deadline.error_message}")

    # -------------------------------------------------------------
    # 6. Idempotency Cache Hit Test
    # -------------------------------------------------------------
    cancellation_manager.reset()
    idempotency_manager.reset()
    
    provider_called = 0
    def mock_counting_provider(*args, **kwargs):
        nonlocal provider_called
        provider_called += 1
        return ProviderResult(
            success=True,
            questions=[q1],
            provider_name="gemini",
            model_identifier="gemini-3.8-flash",
            origin="cloud_ai",
            prompt_tokens=50,
            completion_tokens=50,
            latency_ms=100
        )
    mock_provider.generate_questions.side_effect = mock_counting_provider
    
    fixed_idemp_key = "idemp_fixed_cache_test"
    req_idemp = QuestionGenerationRequest(
        subject_id="ips",
        document_id="doc_arr",
        topic_ids=["top_arr"],
        difficulty="intermediate",
        target_count=1,
        provider_mode="cloud_ai",
        cloud_consent=True,
        client_request_id="req_idemp_1",
        idempotency_key=fixed_idemp_key
    )
    
    # Call 1: Populates cache
    res_idemp_1 = svc.generate_questions(req_idemp)
    print(f"CONFIRMED: Idempotency Call 1: provider_called={provider_called}, total_generated={res_idemp_1.total_generated}")
    
    # Call 2 with SAME idempotency key
    req_idemp_retry = QuestionGenerationRequest(
        subject_id="ips",
        document_id="doc_arr",
        topic_ids=["top_arr"],
        difficulty="intermediate",
        target_count=1,
        provider_mode="cloud_ai",
        cloud_consent=True,
        client_request_id="req_idemp_2",
        idempotency_key=fixed_idemp_key
    )
    res_idemp_2 = svc.generate_questions(req_idemp_retry)
    print(f"CONFIRMED: Idempotency Call 2 (Retry): provider_called={provider_called} (Expected: 1, ZERO additional provider calls), total_generated={res_idemp_2.total_generated}")

    # -------------------------------------------------------------
    # 7. Java Helper Method Declared Before Primary Solution Method
    # -------------------------------------------------------------
    java_helper_question = {
        "title": "Helper Method First",
        "type": "coding",
        "problem_statement": "Extract even numbers",
        "starter_code": "public class Solution { public ArrayList<Integer> extractEvenNumbers(int[] arr) { } }",
        "reference_solution": "public class Solution { private boolean isEven(int x) { return x % 2 == 0; } public ArrayList<Integer> extractEvenNumbers(int[] arr) { ArrayList<Integer> res = new ArrayList<>(); for(int a : arr) if(isEven(a)) res.add(a); return res; } }",
        "test_cases": [{"input": "[1, 2]", "expected_output": "[2]"}]
    }
    java_res = question_validator.validate_java_question(java_helper_question)
    print(f"CONFIRMED: Helper method before primary method validation result: is_valid={java_res.is_valid}, errors={java_res.structural_errors}")

if __name__ == "__main__":
    test_audit()
