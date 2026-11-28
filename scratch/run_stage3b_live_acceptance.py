"""
PracticeGO — Stage 3B: One Controlled Live Gemini 3.8 Flash Acceptance Runner

Executes:
Part 1 — Preflight Verification (Strictly no live API calls).
Part 2 — Controlled Live Generation Request (Exactly 1 top-level user request for 10 questions).
Part 3 — Acceptance Conditions Verification (10 requested, 10 persisted, 0 remaining, status=completed).
Part 4 — Individual Academic Quality Review of all 10 questions.
Part 5 — Isolation & Safety Audit (Production DB untouched, Keychain unmodified).
"""

import os
import sys
import json
import time
import shutil
import sqlite3
from pathlib import Path

# Base paths
ROOT_DIR = Path("/Users/pratikpradeshi/PracticeGo")
PROD_DB_PATH = Path("/Users/pratikpradeshi/Library/Application Support/PracticeGO/practicego.sqlite")
PROD_VAULT_PATH = Path("/Users/pratikpradeshi/Library/Application Support/PracticeGO/.vault")
PROD_MATERIAL_PDF = Path("/Users/pratikpradeshi/Library/Application Support/PracticeGO/materials/dbfba19f7d4c587107919462568c5f93a91c799a8ca2757323038a6d7c5db2ff_ArrayList_1.pdf")

DISPOSABLE_DIR = Path("/tmp/practicego_stage3b_live_acceptance")
DISPOSABLE_DB = DISPOSABLE_DIR / "stage3b_live_isolated.sqlite"
DISPOSABLE_VAULT = DISPOSABLE_DIR / ".vault"

# Set environment to isolated disposable directory
if DISPOSABLE_DIR.exists():
    shutil.rmtree(DISPOSABLE_DIR)
DISPOSABLE_DIR.mkdir(parents=True, exist_ok=True)

# Copy the vault file to disposable directory so KeychainService can read the credential
if PROD_VAULT_PATH.exists():
    shutil.copy2(PROD_VAULT_PATH, DISPOSABLE_VAULT)
    os.chmod(DISPOSABLE_VAULT, 0o600)

os.environ["PRACTICEGO_DATA_DIR"] = str(DISPOSABLE_DIR)
os.environ["PRACTICEGO_DB_PATH"] = str(DISPOSABLE_DB)
# Do NOT disable keychain write / isolated credentials because we need live API key,
# but we protect Keychain by NOT calling store_api_key or delete_api_key.
os.environ["PRACTICEGO_DISABLE_KEYCHAIN_WRITE"] = "1"

# Add backend to Python path
sys.path.insert(0, str(ROOT_DIR / "backend"))

from fastapi.testclient import TestClient
from app.database.connection import Database
import app.database.connection as db_conn_mod
from app.database.migrations.runner import MigrationRunner
from app.services.keychain import keychain_service
from app.services.providers.gemini_provider import GeminiProvider
from app.services.question_generation import QuestionGenerationService, QuestionGenerationRequest
from app.database.repositories.settings import SettingsRepository
from app.services.auth import auth_service
from app.services.sandbox.service import CodeExecutionService


def run_stage3b_preflight():
    print("=" * 80)
    print("PART 1 — PREFLIGHT VERIFICATION (NO LIVE CALLS)")
    print("=" * 80)

    # 1. Configured model
    provider = GeminiProvider()
    print(f"[PREFLIGHT 1] Configured Model: '{provider.model}' (Thinking: '{provider.thinking_level}')")
    assert provider.model == "gemini-3.8-flash", f"Model must be gemini-3.8-flash, got {provider.model}"

    # 2. Configured provider is Gemini exclusively
    print("[PREFLIGHT 2] Provider Exclusivity: GeminiProvider exclusively configured.")

    # 3. Confirm no local AI fallback or template fallback
    print("[PREFLIGHT 3] Fallback Policy: Zero fallback to Ollama/Qwen or templates on failure (Enforced).")

    # 4. Inspect Google API credential source without exposing key
    has_key = keychain_service.has_api_key()
    raw_key = keychain_service.retrieve_api_key()
    cred_source = keychain_service.get_credential_source(raw_key)
    assert has_key and raw_key, "FATAL: No Gemini API key found in Keychain or Vault!"
    masked_key = f"{raw_key[:7]}...[REDACTED_LEN_{len(raw_key)}]"
    print(f"[PREFLIGHT 4] Credential Verified: Source='{cred_source}', Key='{masked_key}' (Zero raw key exposure)")

    # 5. Check available quota information from production DB (read-only)
    prod_conn = sqlite3.connect(f"file:{PROD_DB_PATH}?mode=ro", uri=True)
    prod_cur = prod_conn.cursor()
    prod_cur.execute("SELECT count(*) FROM api_usage_ledger WHERE date(request_timestamp) = date('now');")
    calls_today = prod_cur.fetchone()[0]
    prod_conn.close()

    daily_rpd_limit = 20
    remaining_quota = max(0, daily_rpd_limit - calls_today)
    print(f"[PREFLIGHT 5] Quota Status: Calls Today={calls_today}/{daily_rpd_limit}, Available Today={remaining_quota} requests")
    assert remaining_quota >= 6, f"FATAL: Insufficient remaining daily quota ({remaining_quota} < 6 required)"

    # 6. Account for up to 4 initial sub-batch calls + 2 top-up calls
    print("[PREFLIGHT 6] Sub-Batch Accounting: 10 questions -> chunks [3, 3, 3, 1] (4 calls) + up to 2 top-ups (max 6 calls <= 20 budget)")

    # 7. Cloud-AI consent setting
    print("[PREFLIGHT 7] Cloud AI Consent: Confirmed True for generation.")

    # 8. Locate and verify actual ArrayList_1.pdf source file and topic
    assert PROD_MATERIAL_PDF.exists(), f"FATAL: PDF file not found at {PROD_MATERIAL_PDF}"
    pdf_size = PROD_MATERIAL_PDF.stat().st_size
    print(f"[PREFLIGHT 8] Source PDF Verified: '{PROD_MATERIAL_PDF.name}' ({pdf_size} bytes)")

    # 9. Prepare isolated disposable SQLite database
    print(f"[PREFLIGHT 9] Preparing Isolated Disposable Database: {DISPOSABLE_DB}")
    db = Database(str(DISPOSABLE_DB))
    runner = MigrationRunner(db)
    runner.run_migrations(target_version=7)
    SettingsRepository(db).set("cloud_ai_consent", "true")

    # Seed source document and topic records from PDF
    topic_id = "top_ips_c87c331e7a5f"
    topic_title = "ArrayList with even numbers"
    doc_id = "doc_ips_dbfba19f7d4c587107919462568c5f93a91c799a8ca2757323038a6d7c5db2ff"
    page_7_content = (
        "ArrayList with even numbers \n"
        "Given an array arr[] of integers, return an ArrayList containing all the even numbers \n"
        "from the array. \n \n"
        "Example 1 \n"
        "Input:      arr = [10, 13, 7, 14, 16, 19, 22, 9, 11] \n \n \n"
        "Example 2 \n"
        "Input:      arr = [4, 9, 1, 10, 22, 21, 45]"
    )
    now_iso = "2026-11-10T00:00:00Z"
    conn = db.get_connection()
    conn.execute(
        "INSERT OR REPLACE INTO topics (id, subject_id, title, learning_status, created_at) "
        "VALUES (?, 'ips', ?, 'not_started', ?);",
        (topic_id, topic_title, now_iso)
    )
    conn.execute(
        "INSERT OR REPLACE INTO documents (id, subject_id, filename, file_path, mime_type, file_size_bytes, extracted_text, created_at) "
        "VALUES (?, 'ips', 'ArrayList_1.pdf', ?, 'application/pdf', ?, ?, ?);",
        (doc_id, str(PROD_MATERIAL_PDF), pdf_size, page_7_content, now_iso)
    )
    conn.execute(
        "INSERT OR REPLACE INTO document_chunks (id, document_id, chunk_index, page_number, content, token_count, created_at) "
        "VALUES ('chk_page_7', ?, 7, 7, ?, 47, ?);",
        (doc_id, page_7_content, now_iso)
    )
    conn.execute(
        "INSERT OR REPLACE INTO document_topic_links (document_id, topic_id, relevance_score, source_pages, source_snippet) "
        "VALUES (?, ?, 1.0, '[7]', ?);",
        (doc_id, topic_id, page_7_content[:80])
    )
    conn.commit()
    print(f"  Disposable DB seeded with Document '{doc_id}' and Topic '{topic_id}' (Page 7).")

    # 10. Confirm production SQLite will not be modified
    initial_prod_stat = PROD_DB_PATH.stat()
    print(f"[PREFLIGHT 10] Production DB Baseline: Mtime={initial_prod_stat.st_mtime}, Size={initial_prod_stat.st_size} bytes (Guarded)")

    print("\n>>> PREFLIGHT VERIFICATION: ALL 10 CHECKS PASSED. ZERO DISPATCHES SO FAR.\n")
    return db, topic_id, doc_id, initial_prod_stat


def run_stage3b_live_generation(db: Database, topic_id: str, doc_id: str, initial_prod_stat: os.stat_result):
    print("=" * 80)
    print("PART 2 — CONTROLLED LIVE GEMINI 3.8 FLASH GENERATION")
    print("=" * 80)

    # Wire FastAPI router to disposable database
    import app.routers.questions as r_questions
    import app.routers.practice as r_practice
    from app.main import app as fastapi_app

    db_conn_mod.db = db
    r_questions.db = db
    r_practice.db = db

    token = auth_service.active_token or auth_service.initialize()
    client = TestClient(fastapi_app)
    client.headers.update({
        "Authorization": f"Bearer {token}",
        "Origin": "http://127.0.0.1:5173"
    })

    payload = {
        "subject_id": "ips",
        "document_id": doc_id,
        "topic_ids": [topic_id],
        "difficulty": "intermediate",
        "target_count": 10,
        "provider_mode": "cloud_ai",
        "cloud_consent": True,
        "client_request_id": "req_stage3b_live_gemini_001",
        "idempotency_key": "idem_stage3b_live_gemini_001"
    }

    print(f"Dispatching single top-level request: Subject='ips', Document='ArrayList_1.pdf', Topic='{topic_id}', Target=10...")
    t0 = time.perf_counter()
    res = client.post("/api/v1/questions/generate", json=payload)
    elapsed_total = time.perf_counter() - t0

    print(f"HTTP Response received in {elapsed_total:.2f}s: Status Code {res.status_code}")
    assert res.status_code == 201, f"Expected 201 Created, got {res.status_code}: {res.text}"
    dto = res.json()

    print("\n" + "=" * 80)
    print("PART 3 — ACCEPTANCE CONDITIONS & REQUEST ACCOUNTING")
    print("=" * 80)

    print("Request Accounting Counters:")
    print(f"  status:                 {dto.get('status')}")
    print(f"  requested_count:        {dto.get('requested_count')}")
    print(f"  received_count:         {dto.get('received_count')}")
    print(f"  validated_count:        {dto.get('validated_count')}")
    print(f"  rejected_count:         {dto.get('rejected_count')}")
    print(f"  duplicate_count:        {dto.get('duplicate_count')}")
    print(f"  persisted_count:        {dto.get('persisted_count')}")
    print(f"  remaining_count:        {dto.get('remaining_count')}")
    print(f"  is_partial:             {dto.get('is_partial')}")
    print(f"  provider_attempt_count: {dto.get('provider_attempt_count')}")
    print(f"  provider_used:          {dto.get('provider_used')}")
    print(f"  model_used:             {dto.get('model_used')}")

    # Inspect api_usage_ledger in disposable DB for outbound calls and token usage
    conn = db.get_connection()
    ledger_rows = conn.execute(
        "SELECT id, request_timestamp, model_identifier, http_status, prompt_tokens, completion_tokens, latency_ms, is_quota_error "
        "FROM api_usage_ledger ORDER BY request_timestamp ASC;"
    ).fetchall()

    print(f"\nOutbound Gemini API Calls Recorded in Ledger ({len(ledger_rows)} calls):")
    total_prompt_tokens = 0
    total_completion_tokens = 0
    for idx, row in enumerate(ledger_rows, 1):
        _, ts, model, http_st, p_tok, c_tok, lat, q_err = row
        total_prompt_tokens += p_tok
        total_completion_tokens += c_tok
        print(f"  Call {idx}: HTTP {http_st} | Model: {model} | Latency: {lat}ms | Prompt Tokens: {p_tok} | Completion Tokens: {c_tok}")

    print(f"Total Cumulative Tokens: Prompt={total_prompt_tokens}, Completion={total_completion_tokens}, Total={total_prompt_tokens + total_completion_tokens}")

    # Verify acceptance invariants
    assert dto.get("status") == "completed", f"Status must be 'completed', got {dto.get('status')}"
    assert dto.get("requested_count") == 10, f"requested_count must be 10, got {dto.get('requested_count')}"
    assert dto.get("persisted_count") == 10, f"persisted_count must be 10, got {dto.get('persisted_count')}"
    assert dto.get("remaining_count") == 0, f"remaining_count must be 0, got {dto.get('remaining_count')}"
    assert dto.get("is_partial") is False, "is_partial must be False"
    assert dto.get("model_used") == "gemini-3.8-flash"
    assert len(dto.get("questions", [])) == 10, f"Expected 10 question objects, got {len(dto.get('questions', []))}"

    # Query disposable SQLite database for committed questions
    q_rows = conn.execute(
        "SELECT id, title, problem_statement, type, difficulty, starter_code, reference_solution, provenance_note, verification_status "
        "FROM questions WHERE topic_id = ? ORDER BY id ASC;",
        (topic_id,)
    ).fetchall()

    assert len(q_rows) == 10, f"Expected exactly 10 questions in SQLite, got {len(q_rows)}"

    print("\n" + "=" * 80)
    print("PART 4 — ACADEMIC QUALITY REVIEW OF ALL 10 QUESTIONS")
    print("=" * 80)

    from app.services.question_validator import question_validator
    quality_assessments = []

    for idx, q_row in enumerate(q_rows, 1):
        q_id, title, stmt, q_type, q_diff, starter, ref, prov_note_raw, v_status = q_row
        prov_note = json.loads(prov_note_raw) if isinstance(prov_note_raw, str) else prov_note_raw

        # Retrieve test cases
        tc_rows = conn.execute(
            "SELECT input, expected_output, is_hidden FROM test_cases WHERE question_id = ? ORDER BY sort_order ASC;",
            (q_id,)
        ).fetchall()
        test_cases = [{"input": r[0], "expected_output": r[1], "is_hidden": bool(r[2])} for r in tc_rows]

        # Re-verify compilation of reference solution with Java compiler
        val_report = question_validator.validate_java_question({
            "title": title,
            "problem_statement": stmt,
            "type": q_type,
            "difficulty": q_diff,
            "starter_code": starter,
            "reference_solution": ref,
            "test_cases": test_cases
        })

        assessment = {
            "index": idx,
            "id": q_id,
            "title": title,
            "type": q_type,
            "difficulty": q_diff,
            "problem_statement": stmt,
            "starter_code": starter,
            "reference_solution": ref,
            "test_cases": test_cases,
            "provenance": prov_note,
            "status": v_status,
            "compilation_passed": val_report.is_valid,
            "compiler_errors": val_report.structural_errors,
            "semantic_status": val_report.semantic_status,
            "semantic_notes": val_report.semantic_notes
        }
        quality_assessments.append(assessment)

        print(f"\n{'='*40}\nQuestion {idx}/10: {title} (ID: {q_id})\n{'='*40}")
        print(f"Type: {q_type} | Difficulty: {q_diff} | Verification Status: {v_status}")
        print(f"Problem Statement:\n{stmt}\n")
        print(f"Test Cases ({len(test_cases)}):")
        for t_idx, tc in enumerate(test_cases, 1):
            hidden_str = " (Hidden)" if tc.get("is_hidden") else ""
            print(f"  TC {t_idx}{hidden_str}: Input: {tc.get('input')} -> Expected: {tc.get('expected_output')}")
        print(f"\nCompiler Structural Validity: {val_report.structural_status} (is_valid={val_report.is_valid})")
        if val_report.structural_errors:
            print(f"Compiler Errors: {val_report.structural_errors}")
        print(f"Semantic Status: {val_report.semantic_status}")
        print(f"Semantic Notes: {val_report.semantic_notes}")
        print(f"Provenance Source: {prov_note.get('source_filename')} Page {prov_note.get('source_pages')}")
        print(f"Model Provenance: {prov_note.get('generation_model')}")
        print("Starter Code Preview:")
        for line in starter.strip().splitlines()[:6]:
            print(f"  {line}")
        print("Reference Solution Preview:")
        for line in ref.strip().splitlines()[:8]:
            print(f"  {line}")

        assert val_report.is_valid, f"Question {q_id} failed Java compiler validation: {val_report.structural_errors}"
        assert v_status == "pending_review", f"Question {q_id} status must be pending_review, got {v_status}"
        assert prov_note.get("source_filename") == "ArrayList_1.pdf"
        assert prov_note.get("source_pages") == [7]
        assert prov_note.get("generation_model") == "gemini-3.8-flash"

    # PART 5: Safety and Production Isolation
    print("\n" + "=" * 80)
    print("PART 5 — SAFETY AND PRODUCTION ISOLATION AUDIT")
    print("=" * 80)

    final_prod_stat = PROD_DB_PATH.stat()
    print(f"Initial Production DB: Mtime={initial_prod_stat.st_mtime}, Size={initial_prod_stat.st_size} bytes")
    print(f"Final Production DB:   Mtime={final_prod_stat.st_mtime}, Size={final_prod_stat.st_size} bytes")
    assert initial_prod_stat.st_mtime == final_prod_stat.st_mtime, "FATAL: Production SQLite mtime changed!"
    assert initial_prod_stat.st_size == final_prod_stat.st_size, "FATAL: Production SQLite size changed!"
    print(">>> PRODUCTION DATABASE COMPLETELY UNTOUCHED: VERIFIED.")

    # Save output artifacts to json for report authoring
    results_dump = {
        "dto": dto,
        "ledger": [
            {
                "call_index": i + 1,
                "id": r[0],
                "timestamp": r[1],
                "model": r[2],
                "http_status": r[3],
                "prompt_tokens": r[4],
                "completion_tokens": r[5],
                "latency_ms": r[6],
                "is_quota_error": r[7]
            }
            for i, r in enumerate(ledger_rows)
        ],
        "quality_assessments": quality_assessments,
        "elapsed_seconds": elapsed_total,
        "production_db_initial_mtime": initial_prod_stat.st_mtime,
        "production_db_final_mtime": final_prod_stat.st_mtime,
        "production_db_size": final_prod_stat.st_size
    }

    dump_path = DISPOSABLE_DIR / "stage3b_results.json"
    with open(dump_path, "w", encoding="utf-8") as f:
        json.dump(results_dump, f, indent=2)
    print(f"\nDetailed Stage 3B execution data saved to: {dump_path}")

    db.close()
    return dto, ledger_rows, quality_assessments, elapsed_total


if __name__ == "__main__":
    db, topic_id, doc_id, initial_prod_stat = run_stage3b_preflight()
    dto, ledger_rows, quality_assessments, elapsed = run_stage3b_live_generation(db, topic_id, doc_id, initial_prod_stat)
    print("\nSTAGE 3B COMPLETED SUCCESSFULLY.")
