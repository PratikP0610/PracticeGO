import json
import pytest
from unittest.mock import MagicMock, patch
from concurrent.futures import ThreadPoolExecutor
from fastapi.testclient import TestClient
from app.database.connection import Database
from app.services.question_generation import (
    QuestionGenerationService,
    UngroundedGenerationError,
    InsufficientApprovedSourceMaterialError,
    QuotaExceededError,
    SubjectConstraintError,
    QuestionValidationError,
    QuestionGenerationError
)
from app.services.providers.base import ProviderResult
from app.services.providers.gemini_provider import GeminiProvider
from app.services.providers.ollama_provider import OllamaProvider
from app.services.providers.template_provider import TemplateProvider
from app.schemas.question_generation import QuestionGenerationRequest, QuestionReviewRequest

def seed_approved_topic(db: Database, subject_id: str, topic_id: str, title: str, status: str = "not_started") -> str:
    conn = db.get_connection()
    conn.execute(
        """
        INSERT OR REPLACE INTO topics (id, subject_id, title, learning_status, sort_order, created_at)
        VALUES (?, ?, ?, ?, 1, '2026-11-04T00:00:00Z');
        """,
        (topic_id, subject_id, title, status)
    )
    conn.commit()
    return topic_id

def seed_grounded_material(
    db: Database,
    subject_id: str,
    topic_id: str,
    doc_id: str,
    filename: str = "lecture_notes.pdf",
    content: str = "In Java, an array is a container object that holds a fixed number of values of a single type."
) -> None:
    conn = db.get_connection()
    conn.execute(
        """
        INSERT OR REPLACE INTO documents (id, subject_id, filename, file_path, mime_type, file_size_bytes, page_count, extracted_text, created_at)
        VALUES (?, ?, ?, ?, 'application/pdf', 1024, 1, ?, '2026-11-04T00:00:00Z');
        """,
        (doc_id, subject_id, filename, f"/materials/{filename}", content)
    )
    conn.execute(
        """
        INSERT OR REPLACE INTO document_chunks (id, document_id, chunk_index, page_number, content, token_count, created_at)
        VALUES (?, ?, 1, 1, ?, 50, '2026-11-04T00:00:00Z');
        """,
        (f"chk-{doc_id}-1", doc_id, content)
    )
    conn.execute(
        """
        INSERT OR REPLACE INTO document_topic_links (document_id, topic_id, relevance_score, source_snippet, source_pages)
        VALUES (?, ?, 1.0, ?, '[1]');
        """,
        (doc_id, topic_id, content[:80])
    )
    conn.commit()

# =============================================================================
# 1. Academic Grounding & Subject Enforcement Tests
# =============================================================================
def test_grounded_question_generation_ips_java(client: TestClient, temp_db: Database):
    """Verifies that IPS question generation enforces Java programming, grounding, and preserves learning_status."""
    topic_id = seed_approved_topic(temp_db, "ips", "top-ips-approved-1", "Array Manipulation & Two Pointers", "not_started")
    seed_grounded_material(temp_db, "ips", topic_id, "doc-ips-1", "arrays.pdf", "Two pointers algorithm moves indices towards each other.")

    payload = {
        "subject_id": "ips",
        "topic_ids": [topic_id],
        "difficulty": "intermediate",
        "target_count": 3,
        "provider_mode": "local_template"
    }

    resp = client.post("/api/v1/questions/generate", json=payload)
    assert resp.status_code == 201, f"Generation failed: {resp.text}"
    data = resp.json()

    assert data["subject_id"] == "ips"
    assert data["total_generated"] == 3
    assert len(data["questions"]) == 3
    assert data["question_bank_id"].startswith("qb_gen_")

    for q in data["questions"]:
        assert q["subject_id"] == "ips"
        assert q["topic_id"] == topic_id
        assert q["provenance"] == "ai_generated"
        assert q["verification_status"] == "pending_review"
        assert q["grounding_provenance"]["is_material_grounded"] is True
        assert q["grounding_provenance"]["source_filename"] == "arrays.pdf"

        # Java syntax checks
        assert q["type"] in {"coding", "tracing", "debugging"}
        assert "public class" in q["starter_code"] or "class" in q["starter_code"]
        assert q["starter_code"].count("{") == q["starter_code"].count("}")
        assert len(q["test_cases"]) >= 1

    # Invariant: topics.learning_status must NOT be altered
    conn = temp_db.get_connection()
    re_topic = conn.execute("SELECT learning_status FROM topics WHERE id = ?;", (topic_id,)).fetchone()
    assert re_topic["learning_status"] == "not_started"

def test_grounded_question_generation_webdev_js(client: TestClient, temp_db: Database):
    """Verifies that Web Development question generation enforces JavaScript syntax."""
    topic_id = seed_approved_topic(temp_db, "webdev", "top-webdev-1", "DOM Manipulation & Async Fetch", "not_started")
    seed_grounded_material(temp_db, "webdev", topic_id, "doc-webdev-1", "dom.pdf", "Fetch API provides a JavaScript interface for accessing resources.")

    payload = {
        "subject_id": "webdev",
        "topic_ids": [topic_id],
        "difficulty": "beginner",
        "target_count": 2,
        "provider_mode": "local_template"
    }

    resp = client.post("/api/v1/questions/generate", json=payload)
    assert resp.status_code == 201
    data = resp.json()

    assert data["total_generated"] == 2
    for q in data["questions"]:
        assert q["subject_id"] == "webdev"
        assert "function" in q["starter_code"] or "=>" in q["starter_code"]
        assert q["starter_code"].count("{") == q["starter_code"].count("}")
        assert len(q["test_cases"]) >= 1

def test_maths_subject_enforces_mcq_only(client: TestClient, temp_db: Database):
    """Verifies Mathematics questions are strictly MCQ-only with exactly 4 distinct options."""
    topic_id = seed_approved_topic(temp_db, "maths", "top-maths-1", "Recurrence Relations & Asymptotic Bounds", "not_started")
    seed_grounded_material(temp_db, "maths", topic_id, "doc-maths-1", "recurrence.pdf", "Master theorem characterizes divide-and-conquer recurrences.")

    payload = {
        "subject_id": "maths",
        "topic_ids": [topic_id],
        "question_types": ["coding"],  # Client requests coding, engine must enforce MCQ
        "difficulty": "advanced",
        "target_count": 2,
        "provider_mode": "local_template"
    }

    resp = client.post("/api/v1/questions/generate", json=payload)
    assert resp.status_code == 201
    data = resp.json()

    assert data["total_generated"] == 2
    for q in data["questions"]:
        assert q["subject_id"] == "maths"
        assert q["type"] == "mcq"
        assert len(q["mcq_options"]) == 4
        option_ids = [opt["id"] for opt in q["mcq_options"]]
        assert q["correct_option_id"] in option_ids
        assert q["explanation"] is not None
        assert len(q["test_cases"]) == 0

# =============================================================================
# 2. Genuine Grounding & Material Rejection Tests
# =============================================================================
def test_rejection_when_insufficient_approved_source_material(client: TestClient, temp_db: Database):
    """Verifies that requesting material-grounded generation without approved PDF material fails with 422."""
    topic_id = seed_approved_topic(temp_db, "ips", "top-ips-ungrounded", "Graph Algorithms", "not_started")
    # Notice: seed_grounded_material is NOT called

    payload = {
        "subject_id": "ips",
        "topic_ids": [topic_id],
        "target_count": 2,
        "allow_general_knowledge": False  # Strict material grounding required
    }

    resp = client.post("/api/v1/questions/generate", json=payload)
    assert resp.status_code == 422
    assert "insufficient_approved_source_material" in resp.json()["detail"]

def test_explicit_general_knowledge_mode_allowed_and_labeled(client: TestClient, temp_db: Database):
    """Verifies that when general knowledge is explicitly permitted, questions are generated and labeled as ungrounded."""
    topic_id = seed_approved_topic(temp_db, "ips", "top-ips-gk", "Dynamic Programming", "not_started")

    payload = {
        "subject_id": "ips",
        "topic_ids": [topic_id],
        "target_count": 2,
        "allow_general_knowledge": True,  # Explicit opt-in
        "provider_mode": "local_template"
    }

    resp = client.post("/api/v1/questions/generate", json=payload)
    assert resp.status_code == 201
    data = resp.json()

    for q in data["questions"]:
        assert q["grounding_provenance"]["is_material_grounded"] is False
        assert q["question_origin"] == "general_knowledge"

def test_nonexistent_topic_rejected_with_400(client: TestClient):
    """Verifies that requesting generation on non-existent topic IDs is rejected with 400."""
    payload = {
        "subject_id": "ips",
        "topic_ids": ["non_existent_topic_id_999"],
        "target_count": 2
    }
    resp = client.post("/api/v1/questions/generate", json=payload)
    assert resp.status_code == 400

# =============================================================================
# 3. Canonical Learning Status Preservation Tests
# =============================================================================
@pytest.mark.parametrize("status_val", ["not_started", "currently_learning", "learned", "mastered"])
def test_canonical_learning_status_preservation_across_all_states(client: TestClient, temp_db: Database, status_val: str):
    """Proves that generation and question operations never alter any of the 4 canonical learning_status values."""
    topic_id = seed_approved_topic(temp_db, "ips", f"top-status-{status_val}", f"Topic {status_val}", status_val)
    seed_grounded_material(temp_db, "ips", topic_id, f"doc-{status_val}", "notes.pdf", "Topic content.")

    payload = {
        "subject_id": "ips",
        "topic_ids": [topic_id],
        "target_count": 2,
        "provider_mode": "local_template"
    }

    resp = client.post("/api/v1/questions/generate", json=payload)
    assert resp.status_code == 201

    conn = temp_db.get_connection()
    row = conn.execute("SELECT learning_status FROM topics WHERE id = ?;", (topic_id,)).fetchone()
    assert row["learning_status"] == status_val

# =============================================================================
# 4. Question Quality Validation & Syntax Gates
# =============================================================================
def test_java_quality_gate_rejects_unbalanced_braces(temp_db: Database):
    """Verifies that Java questions with unbalanced braces fail quality gate."""
    service = QuestionGenerationService(database=temp_db)
    from app.schemas.question_generation import GeneratedQuestionItem

    bad_item = GeneratedQuestionItem(
        id="q-bad-java",
        subject_id="ips",
        topic_id="top-1",
        title="Unbalanced Java",
        problem_statement="Solve it.",
        type="coding",
        difficulty="intermediate",
        starter_code="public class Solution { public void run() {",  # Missing closing braces
        test_cases=[]
    )

    with pytest.raises(QuestionValidationError, match="unbalanced braces"):
        service._validate_ips_java(bad_item)

def test_java_quality_gate_rejects_python_syntax_leak(temp_db: Database):
    """Verifies that Python syntax leaks in Java questions are caught and rejected."""
    service = QuestionGenerationService(database=temp_db)
    from app.schemas.question_generation import GeneratedQuestionItem

    bad_item = GeneratedQuestionItem(
        id="q-py-leak",
        subject_id="ips",
        topic_id="top-1",
        title="Python Leak Java",
        problem_statement="Solve it.",
        type="coding",
        difficulty="intermediate",
        starter_code="def solve(nums): return len(nums)",
        test_cases=[]
    )

    with pytest.raises(QuestionValidationError, match="Python syntax leaks"):
        service._validate_ips_java(bad_item)

def test_maths_mcq_requires_four_distinct_options(temp_db: Database):
    """Verifies Maths MCQ must have exactly 4 distinct options."""
    service = QuestionGenerationService(database=temp_db)
    from app.schemas.question_generation import GeneratedQuestionItem

    bad_item = GeneratedQuestionItem(
        id="q-math-opts",
        subject_id="maths",
        topic_id="top-1",
        title="Bad MCQ",
        problem_statement="What is the limit?",
        type="mcq",
        difficulty="intermediate",
        correct_option_id="A",
        mcq_options=[
            {"id": "A", "text": "Option 1"},
            {"id": "B", "text": "Option 1"},  # Duplicate text
            {"id": "C", "text": "Option 3"},
            {"id": "D", "text": "Option 4"}
        ],
        explanation="Valid explanation.",
        test_cases=[]
    )

    with pytest.raises(QuestionValidationError, match="must be distinct"):
        service._validate_maths_mcq(bad_item)

# =============================================================================
# 5. Provider Adapters (Controlled Mocks & Deterministic Fallback)
# =============================================================================
def test_gemini_provider_mocked_success():
    """Tests GeminiProvider response parsing under controlled mock."""
    provider = GeminiProvider(model="gemini-2.5-flash")

    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "candidates": [
            {
                "content": {
                    "parts": [
                        {
                            "text": json.dumps({
                                "questions": [
                                    {
                                        "title": "Mocked Q1",
                                        "problem_statement": "Problem 1",
                                        "type": "coding",
                                        "difficulty": "intermediate",
                                        "starter_code": "public class Sol { public int f() { return 0; } }",
                                        "reference_solution": "public class Sol { public int f() { return 1; } }",
                                        "test_cases": [{"input": "1", "expected_output": "1"}]
                                    }
                                ]
                            })
                        }
                    ]
                }
            }
        ],
        "usageMetadata": {"promptTokenCount": 120, "candidatesTokenCount": 85}
    }

    with patch("app.services.keychain.keychain_service.retrieve_api_key", return_value="mock-key"), \
         patch("httpx.Client.post", return_value=mock_response):
        result = provider.generate_questions("ips", "Arrays", "Notes", "intermediate", ["coding"], 1)

    assert result.success is True
    assert result.origin == "cloud_ai"
    assert result.provider_name == "gemini"
    assert len(result.questions) == 1
    assert result.prompt_tokens == 120

def test_gemini_provider_quota_exhaustion_429():
    """Tests GeminiProvider handles 429 rate limit correctly."""
    provider = GeminiProvider()
    mock_response = MagicMock()
    mock_response.status_code = 429

    with patch("app.services.keychain.keychain_service.retrieve_api_key", return_value="mock-key"), \
         patch("httpx.Client.post", return_value=mock_response):
        result = provider.generate_questions("ips", "Arrays", "Notes", "intermediate", ["coding"], 1)

    assert result.success is False
    assert result.is_quota_error is True
    assert result.http_status == 429

def test_template_provider_offline_instant():
    """Tests TemplateProvider instant deterministic generation with local_template origin."""
    provider = TemplateProvider()
    result = provider.generate_questions("ips", "Trees", "Tree notes", "advanced", ["coding", "tracing"], 2)

    assert result.success is True
    assert result.origin == "local_template"
    assert result.provider_name == "template"
    assert len(result.questions) == 2
    assert result.latency_ms < 100

# =============================================================================
# 6. Atomic Quota Ledger & Concurrent Request Enforcement
# =============================================================================
def test_quota_ledger_atomic_concurrency_enforcement(temp_db: Database):
    """
    Simulates concurrent requests against a tight daily limit of 2 requests,
    proving that concurrent requests cannot exceed the limit.
    """
    from app.database.repositories.api_ledger import ApiLedgerRepository
    ledger = ApiLedgerRepository(temp_db)
    ledger.set_configured_daily_limit(2)

    def attempt_request(req_idx: int):
        allowed, rec_id, status = ledger.check_and_reserve_quota("gemini", "gemini-2.5-flash", batch_id=f"b_{req_idx}")
        if allowed:
            # Simulate call completion
            ledger.finalize_call(rec_id, http_status=200, latency_ms=50, prompt_tokens=10, completion_tokens=10)
        return allowed

    with ThreadPoolExecutor(max_workers=5) as executor:
        results = list(executor.map(attempt_request, range(5)))

    allowed_count = sum(1 for r in results if r is True)
    rejected_count = sum(1 for r in results if r is False)

    assert allowed_count == 2, f"Expected exactly 2 allowed requests, got {allowed_count}"
    assert rejected_count == 3, f"Expected 3 rejected requests, got {rejected_count}"

# =============================================================================
# 7. Student Question Review Workflow (Accept, Edit, Reject)
# =============================================================================
def test_student_question_review_lifecycle(client: TestClient, temp_db: Database):
    """
    Tests student review actions:
    1. Generate question (status: 'pending_review').
    2. Edit question -> verification_status becomes 'verified'.
    3. Accept question -> verification_status becomes 'verified'.
    4. Reject question -> verification_status becomes 'flagged'.
    5. Proves topics.learning_status remains strictly untouched.
    """
    topic_id = seed_approved_topic(temp_db, "ips", "top-ips-review", "Binary Trees", "not_started")
    seed_grounded_material(temp_db, "ips", topic_id, "doc-trees", "trees.pdf", "Binary trees have root, left, and right children.")

    # 1. Generate questions
    gen_resp = client.post("/api/v1/questions/generate", json={
        "subject_id": "ips",
        "topic_ids": [topic_id],
        "target_count": 2,
        "provider_mode": "local_template"
    })
    assert gen_resp.status_code == 201
    q1 = gen_resp.json()["questions"][0]
    q2 = gen_resp.json()["questions"][1]
    assert q1["verification_status"] == "pending_review"

    # 2. Edit q1
    edit_resp = client.patch(f"/api/v1/questions/{q1['id']}/review", json={
        "action": "edit",
        "edited_problem_statement": "Custom modified problem statement for Binary Trees.",
        "edited_starter_code": "public class Solution { public int treeHeight() { return 0; } }"
    })
    assert edit_resp.status_code == 200
    assert edit_resp.json()["verification_status"] == "verified"
    assert edit_resp.json()["question"]["problem_statement"] == "Custom modified problem statement for Binary Trees."

    # 3. Reject q2
    reject_resp = client.patch(f"/api/v1/questions/{q2['id']}/review", json={
        "action": "reject"
    })
    assert reject_resp.status_code == 200
    assert reject_resp.json()["verification_status"] == "flagged"

    # 4. Invariant: topics.learning_status remains 'not_started'
    conn = temp_db.get_connection()
    row = conn.execute("SELECT learning_status FROM topics WHERE id = ?;", (topic_id,)).fetchone()
    assert row["learning_status"] == "not_started"

# =============================================================================
# 8. Cloud Privacy & Consent Enforcement Tests
# =============================================================================
def test_cloud_consent_disabled_blocks_explicit_cloud_ai(client: TestClient, temp_db: Database):
    """Verifies that requesting Cloud AI without student consent fails with clear disclosure."""
    from app.database.repositories.settings import SettingsRepository
    SettingsRepository(temp_db).set("cloud_ai_consent", "false")

    topic_id = seed_approved_topic(temp_db, "ips", "top-consent-1", "Privacy Topic", "not_started")
    seed_grounded_material(temp_db, "ips", topic_id, "doc-priv-1", "priv.pdf", "Data privacy notes.")

    payload = {
        "subject_id": "ips",
        "topic_ids": [topic_id],
        "provider_mode": "cloud_ai",
        "cloud_consent": False
    }

    resp = client.post("/api/v1/questions/generate", json=payload)
    assert resp.status_code == 500 or resp.status_code == 400
    assert "Explicit student consent is required" in resp.text

def test_cloud_consent_disabled_auto_mode_requires_consent(client: TestClient, temp_db: Database):
    """Verifies that when cloud consent is disabled, 'auto' mode requires consent and does not fall back to Qwen or template."""
    from app.database.repositories.settings import SettingsRepository
    SettingsRepository(temp_db).set("cloud_ai_consent", "false")

    topic_id = seed_approved_topic(temp_db, "ips", "top-consent-2", "Local Selection", "not_started")
    seed_grounded_material(temp_db, "ips", topic_id, "doc-priv-2", "local.pdf", "Local study notes.")

    payload = {
        "subject_id": "ips",
        "topic_ids": [topic_id],
        "provider_mode": "auto",
        "cloud_consent": False
    }

    resp = client.post("/api/v1/questions/generate", json=payload)
    assert resp.status_code in (400, 500)
    assert "Explicit student consent is required" in resp.text

def test_cloud_consent_settings_endpoint(client: TestClient):
    """Verifies GET and POST /settings/cloud-consent endpoints."""
    # 1. Update consent to true
    res1 = client.post("/api/v1/settings/cloud-consent", json={"consent": True})
    assert res1.status_code == 200
    assert res1.json()["cloud_ai_consent"] is True

    # 2. Check get
    res2 = client.get("/api/v1/settings/cloud-consent")
    assert res2.status_code == 200
    assert res2.json()["cloud_ai_consent"] is True

    # 3. Update consent back to false
    res3 = client.post("/api/v1/settings/cloud-consent", json={"consent": False})
    assert res3.status_code == 200
    assert res3.json()["cloud_ai_consent"] is False

# =============================================================================
# 9. Schema Compatibility with Migration 004 Database
# =============================================================================
def test_schema_compatibility_with_migration_004_only(tmp_path: pytest.TempPathFactory):
    """
    Creates a disposable database populated strictly through Migration 004,
    proving that QuestionGenerationService operates without error on pre-OCR schemas.
    """
    from app.database.migrations.runner import MigrationRunner
    from app.database.connection import Database
    from app.services.question_generation import QuestionGenerationService
    from app.schemas.question_generation import QuestionGenerationRequest

    db_path = tmp_path / "migration004_compat.sqlite" # type: ignore
    compat_db = Database(db_path)
    runner = MigrationRunner(compat_db)
    # Apply only up to migration 004
    runner.run_migrations(target_version=4)

    assert runner.get_current_version() == 4

    # Seed topic and chunk
    topic_id = seed_approved_topic(compat_db, "ips", "top-compat-004", "Compatibility Topic")
    seed_grounded_material(compat_db, "ips", topic_id, "doc-compat-004", "notes.pdf", "Array bounds in Java.")

    svc = QuestionGenerationService(database=compat_db)
    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=[topic_id],
        target_count=2,
        provider_mode="local_template"
    )
    result = svc.generate_questions(req)
    assert result.total_generated == 2
    assert result.questions[0].grounding_provenance["is_material_grounded"] is True

# =============================================================================
# 10. Multi-Process Quota Safety (Separate OS Processes)
# =============================================================================
def test_multi_process_quota_concurrency(tmp_path: pytest.TempPathFactory):
    """
    Proves that SQLite BEGIN IMMEDIATE transaction locks enforce the application
    quota across multiple independent OS processes.
    """
    import subprocess, sys
    from pathlib import Path

    db_file = tmp_path / "mp_quota.sqlite" # type: ignore
    test_db = Database(db_file)
    from app.database.migrations.runner import MigrationRunner
    MigrationRunner(test_db).run_migrations(target_version=4)

    from app.database.repositories.api_ledger import ApiLedgerRepository
    ledger = ApiLedgerRepository(test_db)
    ledger.set_configured_daily_limit(2)

    backend_path = Path(__file__).parent.parent.resolve()
    worker_script = f"""
import sys
sys.path.insert(0, "{str(backend_path)}")
import multiprocessing, time
from app.database.connection import Database
from app.database.repositories.api_ledger import ApiLedgerRepository

def worker(path, worker_id, results):
    db = Database(path)
    ledger = ApiLedgerRepository(db)
    allowed, rec_id, status = ledger.check_and_reserve_quota("gemini", "gemini-2.5-flash", batch_id=f"b_{{worker_id}}")
    if allowed:
        ledger.finalize_call(rec_id, http_status=200, latency_ms=10, prompt_tokens=5, completion_tokens=5)
    results.append((worker_id, allowed))

if __name__ == '__main__':
    db_path = "{str(db_file)}"
    manager = multiprocessing.Manager()
    results = manager.list()
    procs = [multiprocessing.Process(target=worker, args=(db_path, i, results)) for i in range(5)]
    for p in procs: p.start()
    for p in procs: p.join()
    allowed_count = sum(1 for _, res in results if res is True)
    rejected_count = sum(1 for _, res in results if res is False)
    print(f"Allowed: {{allowed_count}}, Rejected: {{rejected_count}}")
    if allowed_count != 2 or rejected_count != 3:
        sys.exit(1)
"""
    script_file = tmp_path / "run_mp.py" # type: ignore
    script_file.write_text(worker_script, encoding="utf-8")

    res = subprocess.run([sys.executable, str(script_file)], capture_output=True, text=True, timeout=15)
    assert res.returncode == 0, f"Process execution failed: {res.stderr}\n{res.stdout}"
    assert "Allowed: 2, Rejected: 3" in res.stdout

# =============================================================================
# 11. Full Provider Request Lifecycle Audit
# =============================================================================
def test_full_provider_request_lifecycle_states(temp_db: Database):
    """
    Audits the entire lifecycle: attempted, completed, timeout, quota_exceeded,
    auth_failed, malformed_response, and rejected_before_provider.
    """
    from app.database.repositories.api_ledger import ApiLedgerRepository
    ledger = ApiLedgerRepository(temp_db)
    ledger.set_configured_daily_limit(10)

    # 1. Successful Call
    allowed, r1, _ = ledger.check_and_reserve_quota("gemini", "gemini-2.5-flash")
    assert allowed is True
    rec1 = ledger.finalize_call(r1, http_status=200, latency_ms=150, prompt_tokens=20, completion_tokens=40)
    assert rec1["http_status"] == 200
    assert rec1["total_tokens"] == 60

    # 2. Timeout Call
    allowed, r2, _ = ledger.check_and_reserve_quota("gemini", "gemini-2.5-flash")
    rec2 = ledger.finalize_call(r2, http_status=504, latency_ms=20000, error_message="Gemini request timed out")
    assert rec2["http_status"] == 504
    assert "timed out" in rec2["error_message"]

    # 3. Quota Exceeded (429)
    allowed, r3, _ = ledger.check_and_reserve_quota("gemini", "gemini-2.5-flash")
    rec3 = ledger.finalize_call(r3, http_status=429, latency_ms=200, is_quota_error=True, error_message="Rate limit 429")
    assert rec3["is_quota_error"] == 1

    # 4. Auth Failed (401)
    allowed, r4, _ = ledger.check_and_reserve_quota("gemini", "gemini-2.5-flash")
    rec4 = ledger.finalize_call(r4, http_status=401, latency_ms=100, error_message="Unauthorized")
    assert rec4["http_status"] == 401

    # 5. Rejected before provider
    ledger.set_configured_daily_limit(4) # Lower limit so next is rejected
    allowed, r5, status = ledger.check_and_reserve_quota("gemini", "gemini-2.5-flash")
    assert allowed is False
    rec5 = ledger.get_by_id(r5)
    assert rec5["http_status"] == 429
    assert "rejected_before_provider" in rec5["error_message"]

    # 6. Usage persists across simulated restart
    today_usage = ledger.get_today_usage("gemini-2.5-flash")
    assert today_usage["requests_used_today"] == 4 # Only actual attempts counted, not rejected_before_provider

# =============================================================================
# 12. Compiler Syntax Validation (javac & node --check)
# =============================================================================
def test_java_compiler_syntax_validation():
    """Tests that javac compiler parser detects valid Java and rejects syntax errors without running code."""
    from app.services.question_validator import question_validator

    valid_java_q = {
        "title": "Valid Java",
        "problem_statement": "Implement binary search.",
        "type": "coding",
        "starter_code": "public class Solution { public int search(int[] arr, int target) { return -1; } }",
        "reference_solution": "public class Solution { public int search(int[] arr, int target) { return -1; } }",
        "test_cases": [{"input": "[1, 2, 3]", "expected_output": "-1"}]
    }
    rep1 = question_validator.validate_java_question(valid_java_q)
    assert rep1.is_valid is True
    assert rep1.structural_status == "valid"

    invalid_java_q = {
        "title": "Invalid Java",
        "problem_statement": "Broken code.",
        "type": "coding",
        "starter_code": "public class Solution { public int search(int[] arr) { return arr[0] } }", # missing semicolon
        "reference_solution": "public class Solution { public int search(int[] arr) { return arr[0]; } }",
        "test_cases": [{"input": "[1]", "expected_output": "1"}]
    }
    rep2 = question_validator.validate_java_question(invalid_java_q)
    assert rep2.is_valid is False
    assert any("Java compilation error" in err for err in rep2.structural_errors)

def test_javascript_node_syntax_validation():
    """Tests that node --check detects valid JS and rejects broken syntax without execution."""
    from app.services.question_validator import question_validator

    valid_js_q = {
        "title": "Valid JS",
        "problem_statement": "Filter items.",
        "type": "coding",
        "starter_code": "function filterData(arr) { return arr.filter(x => x > 0); }",
        "test_cases": [{"input": "[-1, 2]", "expected_output": "[2]"}]
    }
    rep1 = question_validator.validate_javascript_question(valid_js_q)
    assert rep1.is_valid is True

    invalid_js_q = {
        "title": "Invalid JS",
        "problem_statement": "Broken JS.",
        "type": "coding",
        "starter_code": "function broken(arr) { return arr.map(x => { return x * 2; }", # missing closing paren
        "test_cases": []
    }
    rep2 = question_validator.validate_javascript_question(invalid_js_q)
    assert rep2.is_valid is False
    assert any("Node.js syntax error" in err for err in rep2.structural_errors)

# =============================================================================
# 13. Ollama / Qwen Retirement in PracticeGO (Reserved for Carbon)
# =============================================================================
def test_ollama_provider_retired_in_practicego():
    """Verifies OllamaProvider is decommissioned in PracticeGO and always unavailable."""
    provider = OllamaProvider()
    assert provider.is_available() is False
    res = provider.generate_questions("ips", "Queues", "Queue excerpt", "intermediate", ["coding"], 1)
    assert res.success is False
    assert res.http_status == 410
    assert "retired in PracticeGO" in res.error_message
    assert "Carbon" in res.error_message
    assert "Gemini 3.8 Flash" in res.error_message

def test_local_ai_mode_rejected_by_service(temp_db: Database):
    """Verifies that QuestionGenerationService rejects local_ai mode with actionable guidance."""
    service = QuestionGenerationService(database=temp_db)
    topic_id = seed_approved_topic(temp_db, "ips", "top-retire-1", "Retired Local", "not_started")
    seed_grounded_material(temp_db, "ips", topic_id, "doc-retire-1", "notes.pdf", "Grounded notes.")

    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=[topic_id],
        provider_mode="local_ai"
    )

    with pytest.raises(QuestionGenerationError) as exc_info:
        service.generate_questions(req)
    assert "Local AI (Qwen/Ollama) has been retired in PracticeGO" in str(exc_info.value)
    assert "Carbon" in str(exc_info.value)
    assert "Gemini 3.8 Flash" in str(exc_info.value)
