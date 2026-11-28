"""
PracticeGO — Stage 3A: Offline 10-Question End-to-End Acceptance Verification Script

Traces the complete pipeline across all architectural boundaries:
Frontend API Request -> FastAPI Router -> Generation Service -> Mock Provider -> Java Validator -> Disposable SQLite -> Response DTO -> Frontend Card State.

Validates:
1. Primary 10-question acceptance scenario (8 initial + 2 top-up, 10 persisted, exact accounting).
2. Metadata preservation (PDF, topic, pages, provenance).
3. Navigation survival (GET /api/v1/questions/pending).
4. Review lifecycle (Accept, Edit, Reject).
5. Practice session gate (Only 'verified' permitted in /api/v1/practice/questions).
6. Idempotency replay (Cached return without duplicate persistence).
7. Cancellation preservation (Committed chunks survive).
8. Partial outcome on top-up failure (status='partial', honest accounting).
"""

import sys
import os
import json
import shutil
from pathlib import Path
from unittest.mock import MagicMock, patch

# Configure isolated environment variables BEFORE any application imports
DISPOSABLE_DIR = Path("/tmp/practicego_stage3a_acceptance")
DISPOSABLE_DB = DISPOSABLE_DIR / "stage3a_disposable.sqlite"

if DISPOSABLE_DIR.exists():
    shutil.rmtree(DISPOSABLE_DIR)
DISPOSABLE_DIR.mkdir(parents=True, exist_ok=True)

os.environ["PRACTICEGO_DATA_DIR"] = str(DISPOSABLE_DIR)
os.environ["PRACTICEGO_DB_PATH"] = str(DISPOSABLE_DB)
os.environ["PRACTICEGO_ISOLATED_CREDENTIALS"] = "1"
os.environ["PRACTICEGO_DISABLE_KEYCHAIN_WRITE"] = "1"

# Add backend to Python path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from fastapi.testclient import TestClient
from app.database.connection import Database
import app.database.connection as db_conn_mod
from app.database.migrations.runner import MigrationRunner
from app.services.providers.base import ProviderResult
from app.services.question_generation import QuestionGenerationService, QuestionGenerationRequest
from app.database.repositories.settings import SettingsRepository
from app.services.cancellation import cancellation_manager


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


def format_frontend_outcome_state(response_dto: dict, is_cancelling: bool = False):
    """Exact JavaScript outcome formatting logic from AIGeneratePage.tsx."""
    persisted = response_dto.get("persisted_count") or response_dto.get("successful_count") or len(response_dto.get("questions", []))
    requested = response_dto.get("requested_count") or 10
    remaining = response_dto.get("remaining_count")
    if remaining is None:
        remaining = max(0, requested - persisted)

    if response_dto.get("cancelled") or is_cancelling:
        if persisted > 0:
            return {
                "type": "warning",
                "banner": f"Generation cancelled. {persisted} question{'s' if persisted != 1 else ''} were already saved and remain available for review."
            }
        else:
            return {
                "type": "error",
                "banner": "Generation cancelled. 0 questions were saved."
            }
    elif response_dto.get("status") == "failed" or persisted == 0:
        error_detail = f": {response_dto.get('error_message')}" if response_dto.get("error_message") else "."
        return {
            "type": "error",
            "banner": f"Generation failed. 0 of {requested} questions could be generated{error_detail}"
        }
    elif response_dto.get("is_partial") or response_dto.get("status") == "partial" or remaining > 0:
        error_detail = f" ({response_dto.get('error_message')})" if response_dto.get("error_message") else ""
        return {
            "type": "warning",
            "banner": f"{persisted} of {requested} questions generated and saved. {remaining} question{'s' if remaining != 1 else ''} remain.{error_detail}"
        }
    else:
        return {
            "type": "success",
            "banner": f"{persisted} of {requested} questions generated and saved for review."
        }


def run_stage3a_acceptance():
    print("================================================================================")
    print("Stage 3A: Offline 10-Question End-to-End Acceptance Verification")
    print(f"Disposable Database: {DISPOSABLE_DB}")
    print("================================================================================\n")

    # Step 1: Initialize DB & apply migrations
    db = Database(str(DISPOSABLE_DB))
    runner = MigrationRunner(db)
    runner.run_migrations(target_version=7)
    SettingsRepository(db).set("cloud_ai_consent", "true")

    # Step 2: Seed Approved Topic and Document (ArrayList Operations, ArrayList_1.pdf, Page 7)
    topic_id = "top_stage3a_01"
    doc_id = "doc_stage3a_01"
    now_iso = "2026-11-10T00:00:00Z"
    conn = db.get_connection()
    conn.execute(
        "INSERT OR REPLACE INTO topics (id, subject_id, title, learning_status, unit_title, chapter_title, created_at) "
        "VALUES (?, 'ips', 'ArrayList Operations', 'not_started', 'Unit 2', 'Chapter 4', ?);",
        (topic_id, now_iso)
    )
    conn.execute(
        "INSERT OR REPLACE INTO documents (id, subject_id, filename, file_path, mime_type, file_size_bytes, extracted_text, created_at) "
        "VALUES (?, 'ips', 'ArrayList_1.pdf', '/tmp/ArrayList_1.pdf', 'application/pdf', 2048, 'Detailed lecture notes on ArrayList even numbers and filtering.', ?);",
        (doc_id, now_iso)
    )
    conn.execute(
        "INSERT OR REPLACE INTO document_chunks (id, document_id, chunk_index, page_number, content, token_count, created_at) "
        "VALUES ('chk_stage3a_01', ?, 1, 7, 'ArrayList filtering examples and even number retention.', 45, ?);",
        (doc_id, now_iso)
    )
    conn.execute(
        "INSERT OR REPLACE INTO document_topic_links (document_id, topic_id, relevance_score, source_pages, source_snippet) "
        "VALUES (?, ?, 1.0, '[7]', 'ArrayList with even numbers operations on page 7.');",
        (doc_id, topic_id)
    )
    conn.commit()

    # Step 3: Wire FastAPI routers to disposable database
    import app.routers.questions as r_questions
    import app.routers.practice as r_practice
    from app.main import app as fastapi_app

    db_conn_mod.db = db
    r_questions.db = db
    r_practice.db = db
    from app.services.auth import auth_service
    token = auth_service.active_token or auth_service.initialize()
    client = TestClient(fastapi_app)
    client.headers.update({
        "Authorization": f"Bearer {token}",
        "Origin": "http://127.0.0.1:5173"
    })

    # =========================================================================
    # PRIMARY ACCEPTANCE SCENARIO: 10 Requested -> 8 Initial -> 2 Top-up -> 10 Persisted
    # =========================================================================
    print("--- [PRIMARY SCENARIO] 10 Questions Requested (8 Initial + 2 Top-Up) ---")
    
    # 4 initial sub-batches: [3, 3, 3, 1]
    # sb1 returns 2 (under-return by 1)
    sb1 = [_valid_java_question("ArrayList Filter Evens 1", "filterEvens1", "10"), _valid_java_question("ArrayList Filter Evens 2", "filterEvens2", "20")]
    # sb2 returns 2 (under-return by 1)
    sb2 = [_valid_java_question("ArrayList Filter Evens 3", "filterEvens3", "30"), _valid_java_question("ArrayList Filter Evens 4", "filterEvens4", "40")]
    # sb3 returns 3
    sb3 = [_valid_java_question("ArrayList Filter Evens 5", "filterEvens5", "50"), _valid_java_question("ArrayList Filter Evens 6", "filterEvens6", "60"), _valid_java_question("ArrayList Filter Evens 7", "filterEvens7", "70")]
    # sb4 returns 1
    sb4 = [_valid_java_question("ArrayList Filter Evens 8", "filterEvens8", "80")]
    # Top-up returns exactly 2
    top_up = [_valid_java_question("ArrayList Filter Evens 9", "filterEvens9", "90"), _valid_java_question("ArrayList Filter Evens 10", "filterEvens10", "100")]

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True
    mock_provider.generate_questions.side_effect = [
        ProviderResult(success=True, questions=sb1, provider_name="gemini", model_identifier="gemini-3.8-flash", prompt_tokens=120, completion_tokens=180, http_status=200),
        ProviderResult(success=True, questions=sb2, provider_name="gemini", model_identifier="gemini-3.8-flash", prompt_tokens=120, completion_tokens=180, http_status=200),
        ProviderResult(success=True, questions=sb3, provider_name="gemini", model_identifier="gemini-3.8-flash", prompt_tokens=150, completion_tokens=220, http_status=200),
        ProviderResult(success=True, questions=sb4, provider_name="gemini", model_identifier="gemini-3.8-flash", prompt_tokens=60, completion_tokens=90, http_status=200),
        ProviderResult(success=True, questions=top_up, provider_name="gemini", model_identifier="gemini-3.8-flash", prompt_tokens=120, completion_tokens=180, http_status=200)
    ]

    with patch("app.services.question_generation.GeminiProvider", return_value=mock_provider):
        payload = {
            "subject_id": "ips",
            "document_id": doc_id,
            "topic_ids": [topic_id],
            "difficulty": "intermediate",
            "target_count": 10,
            "provider_mode": "cloud_ai",
            "cloud_consent": True,
            "client_request_id": "req_stage3a_primary_001",
            "idempotency_key": "idem_stage3a_primary_001"
        }
        res = client.post("/api/v1/questions/generate", json=payload)

    assert res.status_code == 201, f"Expected 201 Created, got {res.status_code}: {res.text}"
    dto = res.json()

    print("API Response Accounting:")
    print(f"  status:                 {dto['status']}")
    print(f"  requested_count:        {dto['requested_count']}")
    print(f"  received_count:         {dto['received_count']}")
    print(f"  validated_count:        {dto['validated_count']}")
    print(f"  rejected_count:         {dto['rejected_count']}")
    print(f"  duplicate_count:        {dto['duplicate_count']}")
    print(f"  persisted_count:        {dto['persisted_count']}")
    print(f"  remaining_count:        {dto['remaining_count']}")
    print(f"  is_partial:             {dto['is_partial']}")
    print(f"  provider_attempt_count: {dto['provider_attempt_count']}")
    print(f"  questions returned:     {len(dto['questions'])}")

    # Verification of Response DTO fields
    assert dto["status"] == "completed"
    assert dto["requested_count"] == 10
    assert dto["received_count"] == 10
    assert dto["validated_count"] == 10
    assert dto["rejected_count"] == 0
    assert dto["duplicate_count"] == 0
    assert dto["persisted_count"] == 10
    assert dto["remaining_count"] == 0
    assert dto["is_partial"] is False
    assert dto["provider_attempt_count"] == 5
    assert len(dto["questions"]) == 10

    # Verification of Disposable SQLite database
    conn = db.get_connection()
    cur = conn.execute("SELECT id, title, topic_id, subject_id, verification_status, provenance, provenance_note FROM questions WHERE topic_id = ? ORDER BY title ASC;", (topic_id,))
    rows = cur.fetchall()
    assert len(rows) == 10, f"Expected 10 rows in SQLite, found {len(rows)}"

    print("\nBackend Disposable SQLite Persistence Verified:")
    for r in rows:
        q_id, title, t_id, s_id, v_status, prov, prov_note_raw = r
        prov_note = json.loads(prov_note_raw)
        assert v_status == "pending_review"
        assert s_id == "ips"
        assert t_id == topic_id
        assert prov == "ai_generated"
        assert prov_note["source_filename"] == "ArrayList_1.pdf"
        assert prov_note["source_pages"] == [7]
        assert prov_note["topic_title"] == "ArrayList Operations"
        assert prov_note["generation_model"] == "gemini-3.8-flash"
        assert prov_note["generation_provider"] == "gemini"
        assert prov_note["question_origin"] == "cloud_ai"
        assert prov_note["structural_validity"] == "valid"
        print(f"  [DB] {q_id} | {title} | status: {v_status} | PDF: {prov_note['source_filename']} p.{prov_note['source_pages']}")

    # Frontend Outcome Simulation
    frontend_ui = format_frontend_outcome_state(dto)
    print(f"\nFrontend UI Banner Format: [{frontend_ui['type'].upper()}] \"{frontend_ui['banner']}\"")
    assert frontend_ui["type"] == "success"
    assert frontend_ui["banner"] == "10 of 10 questions generated and saved for review."
    print(">>> PRIMARY 10-QUESTION SCENARIO: PASS\n")

    # =========================================================================
    # SCENARIO B: Navigation Survival & Pending Review Endpoint
    # =========================================================================
    print("--- [SCENARIO B] Navigation Survival (GET /api/v1/questions/pending) ---")
    res_pend = client.get("/api/v1/questions/pending?subject_id=ips")
    assert res_pend.status_code == 200
    pend_items = res_pend.json()
    assert len(pend_items) == 10
    for q in pend_items:
        assert q["verification_status"] == "pending_review"
        prov = json.loads(q["provenance_note"]) if isinstance(q["provenance_note"], str) else q["provenance_note"]
        assert prov["source_filename"] == "ArrayList_1.pdf"
        assert prov["source_pages"] == [7]
    print(f"  Successfully retrieved {len(pend_items)} pending review questions surviving navigation.")
    print(">>> SCENARIO B: PASS\n")

    # =========================================================================
    # SCENARIO C: Review Lifecycle & Practice Session Gate
    # =========================================================================
    print("--- [SCENARIO C] Review Lifecycle (5 Accept, 3 Edit, 2 Reject) & Practice Gate ---")
    question_ids = [r[0] for r in rows]
    # Accept 5
    for q_id in question_ids[:5]:
        r_patch = client.patch(f"/api/v1/questions/{q_id}/review", json={"action": "accept"})
        assert r_patch.status_code == 200
        assert r_patch.json()["verification_status"] == "verified"

    # Edit 3
    for q_id in question_ids[5:8]:
        r_patch = client.patch(f"/api/v1/questions/{q_id}/review", json={
            "action": "edit",
            "edited_problem_statement": "Refined problem statement through student review."
        })
        assert r_patch.status_code == 200
        patch_data = r_patch.json()
        assert patch_data["verification_status"] == "verified"
        if patch_data.get("question"):
            assert patch_data["question"]["problem_statement"] == "Refined problem statement through student review."

    # Reject 2
    for q_id in question_ids[8:10]:
        r_patch = client.patch(f"/api/v1/questions/{q_id}/review", json={"action": "reject"})
        assert r_patch.status_code == 200
        assert r_patch.json()["verification_status"] == "flagged"

    # Verify pending endpoint now returns 0
    res_pend_after = client.get("/api/v1/questions/pending?subject_id=ips")
    assert len(res_pend_after.json()) == 0

    # Verify Practice Session Gate: GET /api/v1/practice/questions
    res_practice = client.get(f"/api/v1/practice/questions?subject_id=ips&topic_id={topic_id}")
    assert res_practice.status_code == 200
    practice_questions = res_practice.json()
    assert len(practice_questions) == 8, f"Expected exactly 8 verified questions for practice, got {len(practice_questions)}"
    practice_ids = {q["id"] for q in practice_questions}
    for q_id in question_ids[:8]:
        assert q_id in practice_ids, f"Expected verified question {q_id} in practice pool"
    for q_id in question_ids[8:10]:
        assert q_id not in practice_ids, f"Rejected question {q_id} leaked into practice pool!"
    print(f"  Practice session query strictly returned {len(practice_questions)} verified questions (0 rejected, 0 pending).")
    print(">>> SCENARIO C: PASS\n")

    # =========================================================================
    # SCENARIO D: Idempotency Replay
    # =========================================================================
    print("--- [SCENARIO D] Idempotency Replay (Re-submitting Same Idempotency Key) ---")
    with patch("app.services.question_generation.GeminiProvider") as mock_cls:
        res_replay = client.post("/api/v1/questions/generate", json=payload)
        # Provider generate_questions method must NOT be called on idempotency cache hit
        assert mock_cls.return_value.generate_questions.call_count == 0

    assert res_replay.status_code == 201
    dto_replay = res_replay.json()
    assert dto_replay["status"] == "completed"
    assert dto_replay["persisted_count"] == 10
    assert len(dto_replay["questions"]) == 10

    # Ensure no duplicate rows were inserted into SQLite
    cur = conn.execute("SELECT count(*) FROM questions WHERE topic_id = ?;", (topic_id,))
    assert cur.fetchone()[0] == 10, "Idempotency replay created duplicate records in SQLite!"
    print("  Idempotency replay returned 10 cached questions with 0 provider calls and 0 duplicate rows in SQLite.")
    print(">>> SCENARIO D: PASS\n")

    # =========================================================================
    # SCENARIO E: Cancellation Preserves Committed Questions
    # =========================================================================
    print("--- [SCENARIO E] Cancellation Preserves Previously Committed Questions ---")
    topic_cancel = "top_stage3a_cancel"
    conn.execute(
        "INSERT OR REPLACE INTO topics (id, subject_id, title, learning_status, created_at) VALUES (?, 'ips', 'Cancel Topic', 'not_started', ?);",
        (topic_cancel, now_iso)
    )
    conn.execute(
        "INSERT OR REPLACE INTO document_topic_links (document_id, topic_id, relevance_score) VALUES (?, ?, 1.0);",
        (doc_id, topic_cancel)
    )
    conn.commit()

    cancel_client_req_id = "req_cancel_e2e_3a"
    sb_c1 = [_valid_java_question("Cancel Q1", "cq1"), _valid_java_question("Cancel Q2", "cq2"), _valid_java_question("Cancel Q3", "cq3")]

    call_count = [0]
    def side_effect_with_cancel(*args, **kwargs):
        call_count[0] += 1
        if call_count[0] == 2:
            # Cancel during sub-batch 2 provider call so sub-batch 1 is already committed
            cancellation_manager.request_cancellation(cancel_client_req_id)
        return ProviderResult(success=True, questions=sb_c1, provider_name="gemini", model_identifier="gemini-3.8-flash", prompt_tokens=100, completion_tokens=150, http_status=200)

    mock_cancel_provider = MagicMock()
    mock_cancel_provider.is_available.return_value = True
    mock_cancel_provider.generate_questions.side_effect = side_effect_with_cancel

    with patch("app.services.question_generation.GeminiProvider", return_value=mock_cancel_provider):
        res_cancel = client.post("/api/v1/questions/generate", json={
            "subject_id": "ips",
            "document_id": doc_id,
            "topic_ids": [topic_cancel],
            "difficulty": "intermediate",
            "target_count": 6,
            "provider_mode": "cloud_ai",
            "cloud_consent": True,
            "client_request_id": cancel_client_req_id
        })

    assert res_cancel.status_code == 201
    dto_cancel = res_cancel.json()
    assert dto_cancel["status"] == "partial"
    assert dto_cancel["cancelled"] is True
    assert dto_cancel["persisted_count"] == 3
    assert dto_cancel["remaining_count"] == 3

    # Check SQLite preservation
    cur = conn.execute("SELECT count(*) FROM questions WHERE topic_id = ?;", (topic_cancel,))
    assert cur.fetchone()[0] == 3

    frontend_cancel_ui = format_frontend_outcome_state(dto_cancel)
    print(f"  Frontend Cancel Banner: [{frontend_cancel_ui['type'].upper()}] \"{frontend_cancel_ui['banner']}\"")
    assert frontend_cancel_ui["type"] == "warning"
    assert "Generation cancelled. 3 questions were already saved" in frontend_cancel_ui["banner"]
    print(">>> SCENARIO E: PASS\n")

    # =========================================================================
    # SCENARIO F: Top-Up Failure Returns Honest Partial Result
    # =========================================================================
    print("--- [SCENARIO F] Top-Up Failure Produces Honest Partial Result ---")
    topic_partial = "top_stage3a_partial"
    conn.execute(
        "INSERT OR REPLACE INTO topics (id, subject_id, title, learning_status, created_at) VALUES (?, 'ips', 'Partial Topic', 'not_started', ?);",
        (topic_partial, now_iso)
    )
    conn.execute(
        "INSERT OR REPLACE INTO document_topic_links (document_id, topic_id, relevance_score) VALUES (?, ?, 1.0);",
        (doc_id, topic_partial)
    )
    conn.commit()

    sb_p1 = [_valid_java_question("Part Q1", "pq1"), _valid_java_question("Part Q2", "pq2"), _valid_java_question("Part Q3", "pq3")]
    sb_p2 = [_valid_java_question("Part Q4", "pq4"), _valid_java_question("Part Q5", "pq5")]

    mock_partial_provider = MagicMock()
    mock_partial_provider.is_available.return_value = True
    # Initial batch 1 returns 3; batch 2 returns 2 (5 total out of 6). Top-up attempt fails with 504.
    mock_partial_provider.generate_questions.side_effect = [
        ProviderResult(success=True, questions=sb_p1, provider_name="gemini", model_identifier="gemini-3.8-flash", prompt_tokens=100, completion_tokens=150, http_status=200),
        ProviderResult(success=True, questions=sb_p2, provider_name="gemini", model_identifier="gemini-3.8-flash", prompt_tokens=80, completion_tokens=120, http_status=200),
        ProviderResult(success=False, questions=[], provider_name="gemini", model_identifier="gemini-3.8-flash", error_message="Provider timeout (504 Gateway Timeout)", http_status=504)
    ]

    with patch("app.services.question_generation.GeminiProvider", return_value=mock_partial_provider):
        res_part = client.post("/api/v1/questions/generate", json={
            "subject_id": "ips",
            "document_id": doc_id,
            "topic_ids": [topic_partial],
            "difficulty": "intermediate",
            "target_count": 6,
            "provider_mode": "cloud_ai",
            "cloud_consent": True,
            "client_request_id": "req_stage3a_partial_001"
        })

    assert res_part.status_code == 201
    dto_part = res_part.json()
    assert dto_part["status"] == "partial"
    assert dto_part["is_partial"] is True
    assert dto_part["persisted_count"] == 5
    assert dto_part["remaining_count"] == 1

    cur = conn.execute("SELECT count(*) FROM questions WHERE topic_id = ?;", (topic_partial,))
    assert cur.fetchone()[0] == 5

    frontend_part_ui = format_frontend_outcome_state(dto_part)
    print(f"  Frontend Partial Banner: [{frontend_part_ui['type'].upper()}] \"{frontend_part_ui['banner']}\"")
    assert frontend_part_ui["type"] == "warning"
    assert "5 of 6 questions generated and saved. 1 question remain." in frontend_part_ui["banner"]
    assert "Provider timeout (504 Gateway Timeout)" in frontend_part_ui["banner"]
    print(">>> SCENARIO F: PASS\n")

    # Clean up disposable directory
    db.close()
    if DISPOSABLE_DIR.exists():
        shutil.rmtree(DISPOSABLE_DIR)

    print("================================================================================")
    print("STAGE 3A OFFLINE ACCEPTANCE VERIFICATION: ALL SCENARIOS PASSED")
    print("================================================================================")


if __name__ == "__main__":
    run_stage3a_acceptance()
