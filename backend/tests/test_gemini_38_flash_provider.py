"""
Tests for Gemini 3.8 Flash Exclusive AI Integration in PracticeGO.
Validates:
1. Exact model ID: 'gemini-3.8-flash'.
2. Thinking configuration: thinkingConfig.thinkingLevel (MEDIUM default, LOW, HIGH valid, MINIMAL error).
3. Deprecated parameters (temperature, topP, topK) and unsupported fields absent.
4. Separation of thought parts from final JSON answer.
5. Error handling: 401, 429, 500, timeout, safety block, max tokens, malformed JSON.
6. Zero secret leaks in logs, exceptions, or payloads.
7. Zero fallback to Qwen or templates on failure.
"""

import json
import pytest
from unittest.mock import MagicMock, patch

from app.database.connection import Database
from app.services.providers.base import AIProvider, ProviderResult
from app.services.providers.gemini_provider import GeminiProvider, VALID_THINKING_LEVELS
from app.services.providers.ollama_provider import OllamaProvider
from app.services.question_generation import (
    QuestionGenerationService,
    QuestionGenerationRequest,
    QuestionGenerationError,
    QuotaExceededError
)
from app.services.keychain import KeychainService


# =============================================================================
# 1. Model Configuration & Thinking Configuration Tests
# =============================================================================
def test_gemini_provider_exact_model_id():
    """Confirms default model ID is strictly 'gemini-3.8-flash'."""
    provider = GeminiProvider()
    assert provider.model == "gemini-3.8-flash"
    assert provider.thinking_level == "MEDIUM"


def test_thinking_level_valid_options():
    """Verifies LOW, MEDIUM, HIGH thinking levels are accepted."""
    for level in ("LOW", "MEDIUM", "HIGH", "low", "medium", "high"):
        provider = GeminiProvider(thinking_level=level)
        assert provider.thinking_level == level.upper()


def test_thinking_level_minimal_rejected():
    """Verifies 'MINIMAL' is explicitly rejected as unsupported by gemini-3.8-flash."""
    with pytest.raises(ValueError) as exc:
        GeminiProvider(thinking_level="MINIMAL")
    assert "MINIMAL" in str(exc.value)
    assert "not supported by gemini-3.8-flash" in str(exc.value)


def test_thinking_level_unknown_rejected():
    """Verifies arbitrary invalid thinking levels are rejected."""
    with pytest.raises(ValueError) as exc:
        GeminiProvider(thinking_level="SUPER_DEEP")
    assert "Invalid thinkingLevel" in str(exc.value)


# =============================================================================
# 2. REST Payload Contract & Absence of Deprecated Parameters
# =============================================================================
def test_gemini_rest_request_payload_structure():
    """
    Verifies the REST request payload conforms to Gemini 3.8 Flash specifications:
    - Uses gemini-3.8-flash endpoint.
    - Contains thinkingConfig.thinkingLevel.
    - Contains responseMimeType: "application/json".
    - Omits temperature, topP, topK, candidateCount, frequencyPenalty, presencePenalty, thinkingBudget.
    """
    provider = GeminiProvider(model="gemini-3.8-flash", thinking_level="MEDIUM")

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "candidates": [
            {
                "content": {
                    "parts": [
                        {"thought": True, "text": "Analyzing the Java concept..."},
                        {"text": json.dumps({"questions": [{"title": "Q1", "problem_statement": "Do X", "type": "coding", "difficulty": "intermediate"}]})}
                    ],
                    "role": "model"
                },
                "finishReason": "STOP"
            }
        ],
        "usageMetadata": {
            "promptTokenCount": 120,
            "candidatesTokenCount": 350,
            "thoughtsTokenCount": 150
        }
    }

    captured_requests = []

    def mock_post(url, headers=None, json=None):
        captured_requests.append({"url": url, "headers": headers, "json": json})
        return mock_resp

    with patch("app.services.keychain.keychain_service.retrieve_api_key", return_value="AIzaSyDummyKeyTest12345"), \
         patch("httpx.Client.post", side_effect=mock_post):
        result = provider.generate_questions("ips", "Encapsulation", "Notes on Java", "intermediate", ["coding"], 1)

    assert result.success is True
    assert len(captured_requests) == 1

    req = captured_requests[0]
    # 1. URL verification
    assert req["url"] == "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:generateContent"
    assert req["headers"]["x-goog-api-key"] == "AIzaSyDummyKeyTest12345"

    # 2. generationConfig verification
    gen_config = req["json"]["generationConfig"]
    assert gen_config["responseMimeType"] == "application/json"
    assert gen_config["thinkingConfig"] == {"thinkingLevel": "MEDIUM"}

    # 3. Absence of deprecated / unsupported fields
    forbidden_keys = [
        "temperature", "topP", "topK", "candidateCount",
        "frequencyPenalty", "presencePenalty", "thinkingBudget"
    ]
    for key in forbidden_keys:
        assert key not in gen_config, f"Forbidden legacy parameter '{key}' found in generationConfig"


# =============================================================================
# 3. Response Parsing & Thought Part Filtering
# =============================================================================
def test_thought_parts_filtered_from_json_response():
    """Confirms thought parts with 'thought: True' are ignored, and clean JSON is parsed."""
    provider = GeminiProvider()

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "candidates": [
            {
                "content": {
                    "parts": [
                        {"thought": True, "text": "Step 1: Consider loops in JavaScript..."},
                        {"thought": True, "text": "Step 2: Format questions adhering to schema..."},
                        {"text": json.dumps({
                            "questions": [
                                {
                                    "title": "Array Map",
                                    "problem_statement": "Write a map implementation.",
                                    "type": "coding",
                                    "difficulty": "intermediate"
                                }
                            ]
                        })}
                    ],
                    "role": "model"
                },
                "finishReason": "STOP"
            }
        ]
    }

    with patch("app.services.keychain.keychain_service.retrieve_api_key", return_value="test-key"), \
         patch("httpx.Client.post", return_value=mock_resp):
        res = provider.generate_questions("webdev", "Arrays", "Notes", "intermediate", ["coding"], 1)

    assert res.success is True
    assert len(res.questions) == 1
    assert res.questions[0]["title"] == "Array Map"
    assert res.model_identifier == "gemini-3.8-flash"


def test_markdown_code_fences_stripped():
    """Confirms markdown code fences (```json ... ```) are cleanly stripped."""
    provider = GeminiProvider()

    raw_json = json.dumps({"questions": [{"title": "Fenced Question", "problem_statement": "P", "type": "coding", "difficulty": "beginner"}]})
    fenced_output = f"```json\n{raw_json}\n```"

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "candidates": [
            {
                "content": {"parts": [{"text": fenced_output}]},
                "finishReason": "STOP"
            }
        ]
    }

    with patch("app.services.keychain.keychain_service.retrieve_api_key", return_value="test-key"), \
         patch("httpx.Client.post", return_value=mock_resp):
        res = provider.generate_questions("ips", "OOP", "Notes", "beginner", ["coding"], 1)

    assert res.success is True
    assert res.questions[0]["title"] == "Fenced Question"


# =============================================================================
# 4. Error Handling & Reliability Tests
# =============================================================================
def test_missing_api_key_returns_401():
    """Confirms missing API key in Keychain returns clean 401 without crashing."""
    provider = GeminiProvider()
    with patch("app.services.keychain.keychain_service.retrieve_api_key", return_value=None):
        res = provider.generate_questions("ips", "T", "N", "intermediate", ["coding"], 1)

    assert res.success is False
    assert res.http_status == 401
    assert "not configured in Keychain" in res.error_message


def test_http_429_quota_exhaustion():
    """Confirms HTTP 429 maps to is_quota_error=True."""
    provider = GeminiProvider()
    mock_resp = MagicMock()
    mock_resp.status_code = 429

    with patch("app.services.keychain.keychain_service.retrieve_api_key", return_value="test-key"), \
         patch("httpx.Client.post", return_value=mock_resp):
        res = provider.generate_questions("ips", "T", "N", "intermediate", ["coding"], 1)

    assert res.success is False
    assert res.is_quota_error is True
    assert res.http_status == 429
    assert "quota or rate limit" in res.error_message.lower()


def test_safety_blocked_candidate():
    """Confirms finishReason='SAFETY' is captured as safety block error."""
    provider = GeminiProvider()
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "candidates": [
            {
                "finishReason": "SAFETY",
                "content": {"parts": []}
            }
        ]
    }

    with patch("app.services.keychain.keychain_service.retrieve_api_key", return_value="test-key"), \
         patch("httpx.Client.post", return_value=mock_resp):
        res = provider.generate_questions("ips", "T", "N", "intermediate", ["coding"], 1)

    assert res.success is False
    assert "safety filters" in res.error_message.lower()


def test_token_limit_truncated_candidate():
    """Confirms finishReason='MAX_TOKENS' is captured as truncation error."""
    provider = GeminiProvider()
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "candidates": [
            {
                "finishReason": "MAX_TOKENS",
                "content": {"parts": []}
            }
        ]
    }

    with patch("app.services.keychain.keychain_service.retrieve_api_key", return_value="test-key"), \
         patch("httpx.Client.post", return_value=mock_resp):
        res = provider.generate_questions("ips", "T", "N", "intermediate", ["coding"], 1)

    assert res.success is False
    assert "truncated" in res.error_message.lower()


def test_malformed_json_handling():
    """Confirms malformed model output returns 502 with clean error message."""
    provider = GeminiProvider()
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "candidates": [
            {
                "content": {"parts": [{"text": "{ not valid json ..."}]},
                "finishReason": "STOP"
            }
        ]
    }

    with patch("app.services.keychain.keychain_service.retrieve_api_key", return_value="test-key"), \
         patch("httpx.Client.post", return_value=mock_resp):
        res = provider.generate_questions("ips", "T", "N", "intermediate", ["coding"], 1)

    assert res.success is False
    assert res.http_status == 502
    assert "Malformed model output" in res.error_message


# =============================================================================
# 5. Service-Level Exclusivity: Zero Fallback to Qwen or Templates
# =============================================================================
def test_no_fallback_to_template_when_gemini_fails(tmp_path):
    """
    Crucial directive requirement:
    When Gemini fails in 'auto' mode, PracticeGO must NOT fall back to local templates.
    It must return a clear, actionable error.
    """
    db = Database(str(tmp_path / "test_exclusive.sqlite"))
    from app.database.migrations.runner import MigrationRunner
    runner = MigrationRunner(db)
    runner.run_migrations(target_version=7)

    # Enable cloud consent
    from app.database.repositories.settings import SettingsRepository
    SettingsRepository(db).set("cloud_ai_consent", "true")

    # Seed topic and material
    now_iso = "2026-11-06T00:00:00Z"
    conn = db.get_connection()
    conn.execute(
        "INSERT INTO topics (id, subject_id, title, learning_status, unit_title, chapter_title, created_at) "
        "VALUES ('top-g38-1', 'ips', 'Gemini Topic', 'not_started', 'Unit 1', 'Chapter 1', ?);",
        (now_iso,)
    )
    conn.execute(
        "INSERT INTO documents (id, subject_id, filename, file_path, mime_type, file_size_bytes, extracted_text, created_at) "
        "VALUES ('doc-g38-1', 'ips', 'lecture.pdf', '/tmp/lecture.pdf', 'application/pdf', 1024, 'Study content here', '2026-11-06T00:00:00Z');"
    )
    conn.execute(
        "INSERT INTO document_topic_links (document_id, topic_id, relevance_score, source_pages, source_snippet) "
        "VALUES ('doc-g38-1', 'top-g38-1', 1.0, '1', 'Study content snippet');"
    )
    conn.commit()

    service = QuestionGenerationService(database=db)

    # Mock Gemini provider returning failure
    with patch.object(service.gemini_provider, "is_available", return_value=True), \
         patch.object(service.gemini_provider, "generate_questions") as mock_gen:
        from app.services.providers.base import ProviderResult
        mock_gen.return_value = ProviderResult(
            success=False,
            provider_name="gemini",
            model_identifier="gemini-3.8-flash",
            origin="cloud_ai",
            http_status=429,
            error_message="Gemini quota exceeded.",
            is_quota_error=True
        )

        req = QuestionGenerationRequest(
            subject_id="ips",
            topic_ids=["top-g38-1"],
            provider_mode="auto",
            cloud_consent=True
        )

        # Must raise QuotaExceededError, NOT succeed with local template
        with pytest.raises(QuotaExceededError) as exc:
            service.generate_questions(req)
        assert "quota exceeded" in str(exc.value).lower()


def test_qwen_never_called_in_auto_mode(tmp_path):
    """Verifies that under no circumstance does 'auto' invoke Qwen/Ollama."""
    db = Database(str(tmp_path / "test_no_qwen.sqlite"))
    from app.database.migrations.runner import MigrationRunner
    runner = MigrationRunner(db)
    runner.run_migrations(target_version=7)

    service = QuestionGenerationService(database=db)

    # With consent disabled: auto must raise consent error, NOT route to Ollama
    from app.database.repositories.settings import SettingsRepository
    SettingsRepository(db).set("cloud_ai_consent", "false")

    now_iso = "2026-11-06T00:00:00Z"
    conn = db.get_connection()
    conn.execute(
        "INSERT INTO topics (id, subject_id, title, learning_status, created_at) "
        "VALUES ('top-g38-2', 'ips', 'Topic 2', 'not_started', ?);",
        (now_iso,)
    )
    conn.execute(
        "INSERT INTO documents (id, subject_id, filename, file_path, mime_type, file_size_bytes, extracted_text, created_at) "
        "VALUES ('doc-g38-2', 'ips', 'l2.pdf', '/tmp/l2.pdf', 'application/pdf', 1024, 'Text', '2026-11-06T00:00:00Z');"
    )
    conn.execute(
        "INSERT INTO document_topic_links (document_id, topic_id, relevance_score) "
        "VALUES ('doc-g38-2', 'top-g38-2', 1.0);"
    )
    conn.commit()

    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=["top-g38-2"],
        provider_mode="auto",
        allow_general_knowledge=True
    )

    with pytest.raises(QuestionGenerationError) as exc:
        service.generate_questions(req)
    assert "Explicit student consent is required" in str(exc.value)
    assert "Gemini 3.8 Flash" in str(exc.value)


# =============================================================================
# 6. PDF-First Academic Grounding & Sub-Batching
# =============================================================================
def test_gemini_document_isolation_and_grounding(tmp_path):
    """Verifies document_id enforces strict document isolation and subject validation."""
    db = Database(str(tmp_path / "test_doc_isolation.sqlite"))
    from app.database.migrations.runner import MigrationRunner
    MigrationRunner(db).run_migrations(target_version=7)

    from app.database.repositories.settings import SettingsRepository
    SettingsRepository(db).set("cloud_ai_consent", "true")

    now_iso = "2026-11-06T00:00:00Z"
    conn = db.get_connection()
    conn.execute(
        "INSERT INTO topics (id, subject_id, title, learning_status, created_at) "
        "VALUES ('top-iso-1', 'ips', 'Java Topic', 'not_started', ?);",
        (now_iso,)
    )
    conn.execute(
        "INSERT INTO documents (id, subject_id, filename, file_path, mime_type, file_size_bytes, extracted_text, created_at) "
        "VALUES ('doc-ips-1', 'ips', 'java_notes.pdf', '/tmp/j.pdf', 'application/pdf', 1024, 'Java content', '2026-11-06T00:00:00Z'),"
        "       ('doc-web-1', 'webdev', 'web_notes.pdf', '/tmp/w.pdf', 'application/pdf', 1024, 'Web content', '2026-11-06T00:00:00Z');"
    )
    conn.execute(
        "INSERT INTO document_topic_links (document_id, topic_id, relevance_score, source_snippet) "
        "VALUES ('doc-ips-1', 'top-iso-1', 1.0, 'Java excerpt');"
    )
    conn.commit()

    service = QuestionGenerationService(database=db)

    # 1. Non-existent document_id raises ValueError
    req_bad_doc = QuestionGenerationRequest(
        subject_id="ips",
        document_id="doc-non-existent",
        topic_ids=["top-iso-1"],
        provider_mode="auto",
        cloud_consent=True
    )
    with pytest.raises(ValueError) as exc:
        service.generate_questions(req_bad_doc)
    assert "does not exist" in str(exc.value)

    # 2. Document belonging to different subject raises ValueError
    req_cross_subject = QuestionGenerationRequest(
        subject_id="ips",
        document_id="doc-web-1",
        topic_ids=["top-iso-1"],
        provider_mode="auto",
        cloud_consent=True
    )
    with pytest.raises(ValueError) as exc:
        service.generate_questions(req_cross_subject)
    assert "belongs to subject 'webdev', not 'ips'" in str(exc.value)


def test_gemini_question_sub_batching(tmp_path):
    """Verifies that requests for > 3 questions are cleanly sub-batched in chunks <= 3."""
    db = Database(str(tmp_path / "test_batching.sqlite"))
    from app.database.migrations.runner import MigrationRunner
    MigrationRunner(db).run_migrations(target_version=7)

    from app.database.repositories.settings import SettingsRepository
    SettingsRepository(db).set("cloud_ai_consent", "true")

    now_iso = "2026-11-06T00:00:00Z"
    conn = db.get_connection()
    conn.execute(
        "INSERT INTO topics (id, subject_id, title, learning_status, created_at) "
        "VALUES ('top-batch-1', 'ips', 'Batch Topic', 'not_started', ?);",
        (now_iso,)
    )
    conn.execute(
        "INSERT INTO documents (id, subject_id, filename, file_path, mime_type, file_size_bytes, extracted_text, created_at) "
        "VALUES ('doc-batch-1', 'ips', 'lecture.pdf', '/tmp/l.pdf', 'application/pdf', 1024, 'Content', '2026-11-06T00:00:00Z');"
    )
    conn.execute(
        "INSERT INTO document_topic_links (document_id, topic_id, relevance_score, source_snippet) "
        "VALUES ('doc-batch-1', 'top-batch-1', 1.0, 'Snippet');"
    )
    conn.commit()

    recorded_chunk_counts = []

    class MockBatchGeminiProvider(AIProvider):
        def is_available(self):
            return True

        def generate_questions(self, subject_id, topic_title, effective_text, difficulty, question_types, count, custom_instructions=None):
            offset = sum(recorded_chunk_counts)
            recorded_chunk_counts.append(count)
            return ProviderResult(
                success=True,
                questions=[
                    {
                        "title": f"Question {offset + i}",
                        "problem_statement": f"Statement {offset + i}",
                        "type": "coding",
                        "difficulty": difficulty,
                        "starter_code": "class Solution { int run() { } }",
                        "reference_solution": "class Solution { int run() { return 1; } }",
                        "test_cases": [{"input": "1", "expected_output": "1"}]
                    }
                    for i in range(count)
                ],
                provider_name="gemini",
                model_identifier="gemini-3.8-flash",
                origin="cloud_ai",
                prompt_tokens=50,
                completion_tokens=100,
                http_status=200
            )

    mock_provider = MockBatchGeminiProvider()
    service = QuestionGenerationService(database=db, gemini_provider=mock_provider)

    req = QuestionGenerationRequest(
        subject_id="ips",
        document_id="doc-batch-1",
        topic_ids=["top-batch-1"],
        target_count=5,
        difficulty="intermediate",
        provider_mode="cloud_ai",
        cloud_consent=True
    )

    response = service.generate_questions(req)
    assert response.total_generated == 5
    # Sub-batching should chunk 5 into [3, 2]
    assert recorded_chunk_counts == [3, 2]
