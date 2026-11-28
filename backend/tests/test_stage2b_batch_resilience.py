import pytest
import sqlite3
import time
from pathlib import Path
from unittest.mock import MagicMock

from app.database.connection import Database
from app.services.providers.base import ProviderResult
from app.services.question_generation import (
    QuestionGenerationService,
    QuestionGenerationRequest,
    QuestionGenerationError,
    QuestionValidationError,
    GenerationTimeoutError,
    QuotaExceededError
)


@pytest.fixture
def isolated_db(tmp_path: Path):
    db_file = tmp_path / "stage2b_resilience_test.sqlite"
    db = Database(str(db_file))
    from app.database.migrations.runner import MigrationRunner
    from app.config import settings
    runner = MigrationRunner(db)
    runner.run_migrations(target_version=settings.max_authorized_migration)
    return db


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
        "reference_solution": "public class Solution { public int broken() { return 1 +; } }",  # Syntax error
        "test_cases": [{"input": "", "expected_output": "1"}]
    }


# =============================================================================
# SCENARIO 1: 3 Valid Questions
# =============================================================================
def test_scenario_01_three_valid_questions_completed(isolated_db: Database):
    """
    Scenario 1: 3 valid questions.
    Requested: 3. Provider returns 3 valid questions.
    Accounting: received=3, validated=3, rejected=0, duplicate=0, persisted=3, remaining=0.
    Status: 'completed'.
    """
    _seed_topic_and_document(isolated_db, "top_s01", "Array Algorithms")
    service = QuestionGenerationService(database=isolated_db)

    mock_q = [
        _valid_java_question("Find Max", "findMax", "10"),
        _valid_java_question("Find Min", "findMin", "1"),
        _valid_java_question("Count Elements", "countElements", "5")
    ]
    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True
    mock_provider.generate_questions.return_value = ProviderResult(
        success=True,
        questions=mock_q,
        provider_name="gemini",
        model_identifier="gemini-3.8-flash",
        prompt_tokens=100,
        completion_tokens=200,
        latency_ms=400
    )
    service.gemini_provider = mock_provider

    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=["top_s01"],
        difficulty="intermediate",
        target_count=3,
        provider_mode="cloud_ai",
        cloud_consent=True
    )
    resp = service.generate_questions(req)

    assert resp.status == "completed"
    assert resp.total_generated == 3
    assert resp.persisted_count == 3
    assert resp.remaining_count == 0
    assert resp.received_count == 3
    assert resp.validated_count == 3
    assert resp.rejected_count == 0
    assert resp.duplicate_count == 0
    assert resp.is_partial is False
    assert resp.cancelled is False

    cur = isolated_db.get_connection().execute("SELECT count(*) FROM questions WHERE topic_id = 'top_s01';")
    assert cur.fetchone()[0] == 3


# =============================================================================
# SCENARIO 2: 2 Valid, 1 Invalid with Successful Top-Up
# =============================================================================
def test_scenario_02_two_valid_one_invalid_with_successful_top_up(isolated_db: Database):
    """
    Scenario 2: 2 valid, 1 invalid.
    Initial call returns 2 valid, 1 invalid. Validated=2, rejected=1, persisted=2.
    Bounded top-up triggers for 1 missing question and succeeds.
    Accounting: requested=3, received=4, validated=3, rejected=1, duplicate=0, persisted=3, remaining=0.
    Status: 'completed'.
    """
    _seed_topic_and_document(isolated_db, "top_s02", "Sorting")
    service = QuestionGenerationService(database=isolated_db)

    initial_q = [
        _valid_java_question("Bubble Sort", "bubbleSort", "1"),
        _invalid_java_question("Broken Sort"),
        _valid_java_question("Insertion Sort", "insertionSort", "2")
    ]
    top_up_q = [
        _valid_java_question("Selection Sort", "selectionSort", "3")
    ]

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True

    def _gen(**kwargs):
        count = kwargs.get("count", 3)
        if count == 3:
            return ProviderResult(
                success=True, questions=initial_q, provider_name="gemini",
                model_identifier="gemini-3.8-flash", prompt_tokens=100, completion_tokens=200
            )
        else:
            return ProviderResult(
                success=True, questions=top_up_q, provider_name="gemini",
                model_identifier="gemini-3.8-flash", prompt_tokens=50, completion_tokens=100
            )

    mock_provider.generate_questions.side_effect = _gen
    service.gemini_provider = mock_provider

    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=["top_s02"],
        difficulty="intermediate",
        target_count=3,
        provider_mode="cloud_ai",
        cloud_consent=True
    )
    resp = service.generate_questions(req)

    assert resp.status == "completed"
    assert resp.total_generated == 3
    assert resp.persisted_count == 3
    assert resp.remaining_count == 0
    assert resp.received_count == 4
    assert resp.validated_count == 3
    assert resp.rejected_count == 1
    assert resp.duplicate_count == 0
    assert resp.provider_attempt_count == 2
    assert resp.is_partial is False

    cur = isolated_db.get_connection().execute("SELECT title FROM questions WHERE topic_id = 'top_s02' ORDER BY title;")
    titles = [r[0] for r in cur.fetchall()]
    assert titles == ["Bubble Sort", "Insertion Sort", "Selection Sort"]


# =============================================================================
# SCENARIO 3: 1 Valid, 2 Invalid (Honest Partial after Top-Up Exhaustion)
# =============================================================================
def test_scenario_03_one_valid_two_invalid_partial_after_top_up_exhaustion(isolated_db: Database):
    """
    Scenario 3: 1 valid, 2 invalid.
    Initial: 1 valid, 2 invalid. Persisted=1, remaining=2.
    Top-up attempt 1 (count 2): returns 2 invalid candidates.
    Top-up attempt 2 (count 2): returns 2 invalid candidates.
    Max top-up attempts (2) exhausted.
    Result: honest partial. status='partial', persisted=1, remaining=2, rejected=6.
    """
    _seed_topic_and_document(isolated_db, "top_s03", "Trees")
    service = QuestionGenerationService(database=isolated_db)

    initial_q = [
        _valid_java_question("Tree Height", "treeHeight", "3"),
        _invalid_java_question("Broken Tree 1"),
        _invalid_java_question("Broken Tree 2")
    ]
    top_up_q = [
        _invalid_java_question("Broken TopUp 1"),
        _invalid_java_question("Broken TopUp 2")
    ]

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True

    def _gen(**kwargs):
        cnt = kwargs.get("count", 3)
        if cnt == 3:
            return ProviderResult(success=True, questions=initial_q, provider_name="gemini", model_identifier="gemini-3.8-flash")
        return ProviderResult(success=True, questions=top_up_q, provider_name="gemini", model_identifier="gemini-3.8-flash")

    mock_provider.generate_questions.side_effect = _gen
    service.gemini_provider = mock_provider

    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=["top_s03"],
        difficulty="intermediate",
        target_count=3,
        provider_mode="cloud_ai",
        cloud_consent=True
    )
    resp = service.generate_questions(req)

    assert resp.status == "partial"
    assert resp.is_partial is True
    assert resp.persisted_count == 1
    assert resp.remaining_count == 2
    assert resp.received_count == 7  # 3 + 2 + 2
    assert resp.validated_count == 1
    assert resp.rejected_count == 6  # 2 + 2 + 2
    assert resp.duplicate_count == 0
    assert resp.provider_attempt_count == 3

    cur = isolated_db.get_connection().execute("SELECT title FROM questions WHERE topic_id = 'top_s03';")
    rows = cur.fetchall()
    assert len(rows) == 1
    assert rows[0][0] == "Tree Height"


# =============================================================================
# SCENARIO 4: All Questions Invalid
# =============================================================================
def test_scenario_04_all_questions_invalid_raises_validation_error(isolated_db: Database):
    """
    Scenario 4: All questions invalid.
    Provider returns 2 questions, both failing Java validation.
    Service cleanly raises QuestionValidationError and persists 0 questions.
    """
    _seed_topic_and_document(isolated_db, "top_s04", "Graphs")
    service = QuestionGenerationService(database=isolated_db)

    mock_q = [
        _invalid_java_question("Broken Graph 1"),
        _invalid_java_question("Broken Graph 2")
    ]
    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True
    mock_provider.generate_questions.return_value = ProviderResult(
        success=True, questions=mock_q, provider_name="gemini", model_identifier="gemini-3.8-flash"
    )
    service.gemini_provider = mock_provider

    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=["top_s04"],
        difficulty="intermediate",
        target_count=2,
        provider_mode="cloud_ai",
        cloud_consent=True
    )

    with pytest.raises(QuestionValidationError) as exc_info:
        service.generate_questions(req)

    assert "Java compilation error in reference solution" in str(exc_info.value)
    cur = isolated_db.get_connection().execute("SELECT count(*) FROM questions WHERE topic_id = 'top_s04';")
    assert cur.fetchone()[0] == 0


# =============================================================================
# SCENARIO 5: Malformed Gemini Response
# =============================================================================
def test_scenario_05_malformed_provider_response_handling(isolated_db: Database):
    """
    Scenario 5: Malformed Gemini response.
    Provider fails with unparseable or malformed output (http_status 500).
    Service raises QuestionGenerationError, commits 0 questions, finalizes ledger.
    """
    _seed_topic_and_document(isolated_db, "top_s05", "Dynamic Programming")
    service = QuestionGenerationService(database=isolated_db)

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True
    mock_provider.generate_questions.return_value = ProviderResult(
        success=False,
        provider_name="gemini",
        model_identifier="gemini-3.8-flash",
        http_status=500,
        error_message="Malformed JSON response from Gemini provider"
    )
    service.gemini_provider = mock_provider

    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=["top_s05"],
        difficulty="intermediate",
        target_count=2,
        provider_mode="cloud_ai",
        cloud_consent=True
    )

    with pytest.raises(QuestionGenerationError) as exc_info:
        service.generate_questions(req)

    assert "Malformed JSON response" in str(exc_info.value)
    cur = isolated_db.get_connection().execute("SELECT count(*) FROM questions WHERE topic_id = 'top_s05';")
    assert cur.fetchone()[0] == 0


# =============================================================================
# SCENARIO 6: Batch 1 Succeeds, Batch 2 Fails
# =============================================================================
def test_scenario_06_batch_one_succeeds_batch_two_fails_partial(isolated_db: Database):
    """
    Scenario 6: Batch 1 succeeds, batch 2 fails.
    Requested: 6 (chunks [3, 3]).
    Sub-batch 1: 3 valid questions persisted.
    Sub-batch 2: fails with 504 Timeout.
    Service preserves Batch 1 questions and returns honest partial result.
    """
    _seed_topic_and_document(isolated_db, "top_s06", "Recursion")
    service = QuestionGenerationService(database=isolated_db)

    batch1_q = [
        _valid_java_question("Factorial", "factorial", "120"),
        _valid_java_question("Fibonacci", "fibonacci", "5"),
        _valid_java_question("Sum to N", "sumToN", "55")
    ]

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True
    mock_provider.generate_questions.side_effect = [
        ProviderResult(success=True, questions=batch1_q, provider_name="gemini", model_identifier="gemini-3.8-flash"),
        ProviderResult(success=False, is_timeout=True, http_status=504, error_message="Gemini API timeout after 120s", provider_name="gemini", model_identifier="gemini-3.8-flash")
    ]
    service.gemini_provider = mock_provider

    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=["top_s06"],
        difficulty="intermediate",
        target_count=6,
        provider_mode="cloud_ai",
        cloud_consent=True
    )
    resp = service.generate_questions(req)

    assert resp.status == "partial"
    assert resp.is_partial is True
    assert resp.persisted_count == 3
    assert resp.remaining_count == 3
    assert resp.received_count == 3
    assert resp.validated_count == 3
    assert resp.rejected_count == 0
    assert resp.duplicate_count == 0
    assert resp.provider_attempt_count == 2
    assert "timeout" in (resp.error_message or "").lower()

    cur = isolated_db.get_connection().execute("SELECT count(*) FROM questions WHERE topic_id = 'top_s06';")
    assert cur.fetchone()[0] == 3


# =============================================================================
# SCENARIO 7: 10-Question Scenario (8 Valid, 2 Invalid -> Top-up 2 -> 10 Persisted)
# =============================================================================
def test_scenario_07_ten_question_scenario_eight_valid_two_invalid_top_up_two_persisted_ten(isolated_db: Database):
    """
    Scenario 7: Authoritative 10-question acceptance scenario.
    Requested: 10 (chunk sizes [3, 3, 3, 1]).
    Sub-batches return 10 total: 8 valid, 2 invalid.
    Initial state: 8 persisted, 2 remaining, 2 rejected.
    Bounded top-up triggers for exactly 2 questions (count=2).
    Top-up returns 2 valid questions.
    Final state: status='completed', requested=10, received=12, validated=10, rejected=2,
                 duplicate=0, persisted=10, remaining=0.
    """
    _seed_topic_and_document(isolated_db, "top_s07", "Complex Data Structures")
    service = QuestionGenerationService(database=isolated_db)

    # Sub-batch 1 (count 3): 3 valid
    sb1 = [
        _valid_java_question("Q1_Stack", "q1", "1"),
        _valid_java_question("Q2_Queue", "q2", "2"),
        _valid_java_question("Q3_Deque", "q3", "3")
    ]
    # Sub-batch 2 (count 3): 2 valid, 1 invalid
    sb2 = [
        _valid_java_question("Q4_PriorityQueue", "q4", "4"),
        _invalid_java_question("Q5_BrokenHeap"),
        _valid_java_question("Q6_BinaryHeap", "q6", "6")
    ]
    # Sub-batch 3 (count 3): 2 valid, 1 invalid
    sb3 = [
        _valid_java_question("Q7_Trie", "q7", "7"),
        _valid_java_question("Q8_SuffixTree", "q8", "8"),
        _invalid_java_question("Q9_BrokenTrie")
    ]
    # Sub-batch 4 (count 1): 1 valid
    sb4 = [
        _valid_java_question("Q10_SegmentTree", "q10", "10")
    ]
    # Top-up (count 2): 2 valid
    top_up = [
        _valid_java_question("Q11_FenwickTree", "q11", "11"),
        _valid_java_question("Q12_DisjointSet", "q12", "12")
    ]

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True

    def _gen(**kwargs):
        s_idx = kwargs.get("sub_batch_index", 1)
        cnt = kwargs.get("count", 3)
        if s_idx == 1:
            return ProviderResult(success=True, questions=sb1, provider_name="gemini", model_identifier="gemini-3.8-flash")
        elif s_idx == 2:
            return ProviderResult(success=True, questions=sb2, provider_name="gemini", model_identifier="gemini-3.8-flash")
        elif s_idx == 3:
            return ProviderResult(success=True, questions=sb3, provider_name="gemini", model_identifier="gemini-3.8-flash")
        elif s_idx == 4:
            return ProviderResult(success=True, questions=sb4, provider_name="gemini", model_identifier="gemini-3.8-flash")
        else:
            # Top-up attempt
            assert cnt == 2, f"Expected top-up to request exactly 2 missing questions, got {cnt}"
            return ProviderResult(success=True, questions=top_up, provider_name="gemini", model_identifier="gemini-3.8-flash")

    mock_provider.generate_questions.side_effect = _gen
    service.gemini_provider = mock_provider

    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=["top_s07"],
        difficulty="intermediate",
        target_count=10,
        provider_mode="cloud_ai",
        cloud_consent=True
    )
    resp = service.generate_questions(req)

    assert resp.status == "completed"
    assert resp.requested_count == 10
    assert resp.received_count == 12  # 10 initial + 2 top-up
    assert resp.validated_count == 10  # 8 initial + 2 top-up
    assert resp.rejected_count == 2
    assert resp.duplicate_count == 0
    assert resp.persisted_count == 10
    assert resp.remaining_count == 0
    assert resp.is_partial is False
    assert resp.provider_attempt_count == 5  # 4 initial chunks + 1 top-up

    cur = isolated_db.get_connection().execute("SELECT count(*) FROM questions WHERE topic_id = 'top_s07';")
    assert cur.fetchone()[0] == 10


# =============================================================================
# SCENARIO 8: Invalid Top-Up Candidates
# =============================================================================
def test_scenario_08_invalid_top_up_candidates_returns_honest_partial(isolated_db: Database):
    """
    Scenario 8: Invalid top-up candidates.
    Initial: 2 valid, 1 invalid.
    Top-up attempt 1 (count 1): returns 1 invalid question.
    Top-up attempt 2 (count 1): returns 1 invalid question.
    Service returns honest partial preserving the initial 2 questions.
    Accounting: requested=3, received=5, validated=2, rejected=3, persisted=2, remaining=1.
    """
    _seed_topic_and_document(isolated_db, "top_s08", "Bit Manipulation")
    service = QuestionGenerationService(database=isolated_db)

    initial_q = [
        _valid_java_question("Bitwise AND", "bitAnd", "1"),
        _invalid_java_question("Broken Bitwise"),
        _valid_java_question("Bitwise XOR", "bitXor", "2")
    ]
    invalid_candidate = [_invalid_java_question("Broken TopUp Candidate")]

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True
    mock_provider.generate_questions.side_effect = [
        ProviderResult(success=True, questions=initial_q, provider_name="gemini", model_identifier="gemini-3.8-flash"),
        ProviderResult(success=True, questions=invalid_candidate, provider_name="gemini", model_identifier="gemini-3.8-flash"),
        ProviderResult(success=True, questions=invalid_candidate, provider_name="gemini", model_identifier="gemini-3.8-flash")
    ]
    service.gemini_provider = mock_provider

    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=["top_s08"],
        difficulty="intermediate",
        target_count=3,
        provider_mode="cloud_ai",
        cloud_consent=True
    )
    resp = service.generate_questions(req)

    assert resp.status == "partial"
    assert resp.is_partial is True
    assert resp.persisted_count == 2
    assert resp.remaining_count == 1
    assert resp.received_count == 5  # 3 + 1 + 1
    assert resp.validated_count == 2
    assert resp.rejected_count == 3  # 1 initial + 2 top-up
    assert resp.duplicate_count == 0
    assert resp.provider_attempt_count == 3

    cur = isolated_db.get_connection().execute("SELECT count(*) FROM questions WHERE topic_id = 'top_s08';")
    assert cur.fetchone()[0] == 2


# =============================================================================
# SCENARIO 9: Top-Up Timeout
# =============================================================================
def test_scenario_09_top_up_timeout_preserves_persisted_questions(isolated_db: Database):
    """
    Scenario 9: Top-up timeout.
    Initial: 2 valid, 1 invalid (2 persisted).
    Top-up attempt 1 encounters provider timeout (504).
    Top-up halts immediately without further retries.
    Previously persisted questions are preserved.
    """
    _seed_topic_and_document(isolated_db, "top_s09", "Hash Tables")
    service = QuestionGenerationService(database=isolated_db)

    initial_q = [
        _valid_java_question("HashMap Put", "hashPut", "1"),
        _invalid_java_question("Broken Hash"),
        _valid_java_question("HashMap Get", "hashGet", "2")
    ]

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True
    mock_provider.generate_questions.side_effect = [
        ProviderResult(success=True, questions=initial_q, provider_name="gemini", model_identifier="gemini-3.8-flash"),
        ProviderResult(success=False, is_timeout=True, http_status=504, error_message="Top-up provider timeout", provider_name="gemini", model_identifier="gemini-3.8-flash")
    ]
    service.gemini_provider = mock_provider

    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=["top_s09"],
        difficulty="intermediate",
        target_count=3,
        provider_mode="cloud_ai",
        cloud_consent=True
    )
    resp = service.generate_questions(req)

    assert resp.status == "partial"
    assert resp.is_partial is True
    assert resp.persisted_count == 2
    assert resp.remaining_count == 1
    assert resp.received_count == 3
    assert resp.validated_count == 2
    assert resp.rejected_count == 1
    assert resp.provider_attempt_count == 2

    cur = isolated_db.get_connection().execute("SELECT count(*) FROM questions WHERE topic_id = 'top_s09';")
    assert cur.fetchone()[0] == 2


# =============================================================================
# SCENARIO 10: Duplicate Questions Across Batches Discarded & Shortage Recovered via Top-Up
# =============================================================================
def test_scenario_10_duplicate_questions_across_batches_discarded(isolated_db: Database):
    """
    Scenario 10: Duplicate questions across batches.
    Target: 5 (chunks [3, 2]).
    Sub-batch 1 returns: Q1, Q2, Q3 (all valid).
    Sub-batch 2 returns: Q1 (duplicate of Sub-batch 1), Q4 (valid new question).
    Q1 in Sub-batch 2 is detected as duplicate and discarded (duplicate_count += 1).
    Duplicate question is NEVER persisted twice.
    Shortage (persisted=4, target=5) triggers bounded top-up for 1 question.
    Top-up returns Q5 (valid new question).
    Accounting: received=6, validated=5, rejected=0, duplicate=1, persisted=5, remaining=0.
    """
    _seed_topic_and_document(isolated_db, "top_s10", "String Algorithms")
    service = QuestionGenerationService(database=isolated_db)

    sb1_q = [
        _valid_java_question("Reverse String", "revStr", "1", statement="Detailed algorithmic problem statement on reverse string."),
        _valid_java_question("Palindrome Check", "isPal", "2", statement="Detailed algorithmic problem statement on palindrome check."),
        _valid_java_question("Count Vowels", "cntVow", "3", statement="Detailed algorithmic problem statement on counting vowels.")
    ]
    # Q1 duplicate + Q4 valid in sub-batch 2
    sb2_q = [
        _valid_java_question("Reverse String", "revStr", "1", statement="Detailed algorithmic problem statement on reverse string."),
        _valid_java_question("String Anagram", "isAnagram", "4", statement="Detailed algorithmic problem statement on string anagram.")
    ]
    # Top-up returns Q5 to satisfy shortage caused by duplicate
    sb3_top_up = [
        _valid_java_question("Longest Substring", "lenOfLongest", "5", statement="Detailed algorithmic problem statement on longest substring.")
    ]

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True
    mock_provider.generate_questions.side_effect = [
        ProviderResult(success=True, questions=sb1_q, provider_name="gemini", model_identifier="gemini-3.8-flash"),
        ProviderResult(success=True, questions=sb2_q, provider_name="gemini", model_identifier="gemini-3.8-flash"),
        ProviderResult(success=True, questions=sb3_top_up, provider_name="gemini", model_identifier="gemini-3.8-flash")
    ]
    service.gemini_provider = mock_provider

    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=["top_s10"],
        difficulty="intermediate",
        target_count=5,
        provider_mode="cloud_ai",
        cloud_consent=True
    )
    resp = service.generate_questions(req)

    assert resp.persisted_count == 5
    assert resp.remaining_count == 0
    assert resp.received_count == 6  # 3 + 2 + 1
    assert resp.validated_count == 5
    assert resp.rejected_count == 0
    assert resp.duplicate_count == 1
    assert resp.status == "completed"
    assert resp.is_partial is False
    assert resp.provider_attempt_count == 3

    cur = isolated_db.get_connection().execute("SELECT title FROM questions WHERE topic_id = 'top_s10';")
    titles = [r[0] for r in cur.fetchall()]
    assert len(titles) == 5
    assert titles.count("Reverse String") == 1
    assert "Longest Substring" in titles


# =============================================================================
# SCENARIO 11: Duplicate Questions During Top-Up Discarded
# =============================================================================
def test_scenario_11_duplicate_questions_during_top_up_discarded(isolated_db: Database):
    """
    Scenario 11: Duplicate questions during top-up.
    Initial: 2 valid, 1 invalid (2 persisted, 1 missing).
    Top-up attempt 1 (count 1): returns candidate that is a duplicate of Q1. Discarded (duplicate_count += 1).
    Top-up attempt 2 (count 1): returns a new valid question Q4. Persisted!
    Final status: 'completed', persisted=3, duplicate=1, rejected=1.
    """
    _seed_topic_and_document(isolated_db, "top_s11", "Heaps")
    service = QuestionGenerationService(database=isolated_db)

    q1 = _valid_java_question("Heap Insert", "heapIns", "1", statement="Detailed algorithmic problem statement for heap insert.")
    q2 = _invalid_java_question("Broken Heap")
    q3 = _valid_java_question("Heap Extract", "heapExt", "2", statement="Detailed algorithmic problem statement for heap extract.")
    initial_q = [q1, q2, q3]

    # Duplicate candidate during top-up (same title as Q1)
    dup_top_up = [_valid_java_question("Heap Insert", "heapIns", "1", statement="Detailed algorithmic problem statement for heap insert.")]
    # Valid new candidate on second top-up attempt
    valid_top_up = [_valid_java_question("Heap Peak", "heapPeak", "3", statement="Detailed algorithmic problem statement for heap peak.")]

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True
    mock_provider.generate_questions.side_effect = [
        ProviderResult(success=True, questions=initial_q, provider_name="gemini", model_identifier="gemini-3.8-flash"),
        ProviderResult(success=True, questions=dup_top_up, provider_name="gemini", model_identifier="gemini-3.8-flash"),
        ProviderResult(success=True, questions=valid_top_up, provider_name="gemini", model_identifier="gemini-3.8-flash")
    ]
    service.gemini_provider = mock_provider

    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=["top_s11"],
        difficulty="intermediate",
        target_count=3,
        provider_mode="cloud_ai",
        cloud_consent=True
    )
    resp = service.generate_questions(req)

    assert resp.status == "completed"
    assert resp.persisted_count == 3
    assert resp.remaining_count == 0
    assert resp.received_count == 5  # 3 initial + 1 top-up + 1 top-up
    assert resp.validated_count == 3  # Q1, Q3, Valid_TopUp
    assert resp.rejected_count == 1  # Q2
    assert resp.duplicate_count == 1  # Dup_TopUp
    assert resp.provider_attempt_count == 3

    cur = isolated_db.get_connection().execute("SELECT title FROM questions WHERE topic_id = 'top_s11';")
    titles = [r[0] for r in cur.fetchall()]
    assert len(titles) == 3
    assert "Heap Insert" in titles
    assert "Heap Extract" in titles
    assert "Heap Peak" in titles
    assert titles.count("Heap Insert") == 1


# =============================================================================
# SCENARIO 12: Database Transaction Failure Does Not Increment Persisted Count
# =============================================================================
def test_scenario_12_database_transaction_failure_does_not_increment_persisted_count(isolated_db: Database, monkeypatch):
    """
    Scenario 12: Database transaction failure.
    If a persistence transaction fails (e.g. disk failure / operational error),
    the reported persisted count must not increase and must reflect only
    successfully committed questions.
    """
    _seed_topic_and_document(isolated_db, "top_s12", "Matrix Operations")
    service = QuestionGenerationService(database=isolated_db)

    mock_q = [
        _valid_java_question("Matrix Transpose", "transpose", "1"),
        _valid_java_question("Matrix Multiply", "multiply", "2")
    ]
    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True
    mock_provider.generate_questions.return_value = ProviderResult(
        success=True, questions=mock_q, provider_name="gemini", model_identifier="gemini-3.8-flash"
    )
    service.gemini_provider = mock_provider

    # Force database persistence to fail
    def _fail_persist(*args, **kwargs):
        raise sqlite3.OperationalError("disk I/O error during persistence transaction")

    monkeypatch.setattr(service, "_persist_sub_batch_questions", _fail_persist)

    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=["top_s12"],
        difficulty="intermediate",
        target_count=2,
        provider_mode="cloud_ai",
        cloud_consent=True
    )

    with pytest.raises(QuestionGenerationError) as exc_info:
        service.generate_questions(req)

    assert "Database persistence failure" in str(exc_info.value)
    cur = isolated_db.get_connection().execute("SELECT count(*) FROM questions WHERE topic_id = 'top_s12';")
    assert cur.fetchone()[0] == 0


# =============================================================================
# SCENARIO 13: Cancellation Between Batches Preserves First Batch
# =============================================================================
def test_scenario_13_cancellation_between_batches_preserves_first_batch(isolated_db: Database, monkeypatch: pytest.MonkeyPatch):
    """
    Scenario 13: Cancellation between batches.
    Target: 6 (chunks [3, 3]).
    Sub-batch 1 persists 3 valid questions.
    Client cancels request right after Sub-batch 1 persistence finishes.
    Sub-batch 2 is aborted without calling provider.
    Sub-batch 1 questions remain safely committed in SQLite.
    Response: status='partial', cancelled=True, persisted_count=3, remaining_count=3.
    """
    _seed_topic_and_document(isolated_db, "top_s13", "Divide and Conquer")
    service = QuestionGenerationService(database=isolated_db)
    client_req_id = "req_cancel_between_batches_s13"

    sb1_q = [
        _valid_java_question("Merge Sort", "mergeSort", "1"),
        _valid_java_question("Quick Sort", "quickSort", "2"),
        _valid_java_question("Binary Search", "binSearch", "3")
    ]

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True
    mock_provider.generate_questions.return_value = ProviderResult(
        success=True, questions=sb1_q, provider_name="gemini", model_identifier="gemini-3.8-flash"
    )
    service.gemini_provider = mock_provider

    # Trigger cancellation right after Sub-batch 1 persistence finishes
    orig_persist = service._persist_sub_batch_questions

    def _persist_and_cancel(*args, **kwargs):
        res = orig_persist(*args, **kwargs)
        service.cancellation_manager.request_cancellation(client_req_id)
        return res

    monkeypatch.setattr(service, "_persist_sub_batch_questions", _persist_and_cancel)

    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=["top_s13"],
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
    assert resp.persisted_count == 3
    assert resp.remaining_count == 3
    assert resp.received_count == 3
    assert resp.validated_count == 3
    assert resp.provider_attempt_count == 1  # Sub-batch 2 was never dispatched

    cur = isolated_db.get_connection().execute("SELECT count(*) FROM questions WHERE topic_id = 'top_s13';")
    assert cur.fetchone()[0] == 3


# =============================================================================
# SCENARIO 14: Deadline Reached During Top-Up Preserves Partial
# =============================================================================
def test_scenario_14_deadline_reached_during_top_up_preserves_partial(isolated_db: Database, monkeypatch):
    """
    Scenario 14: Deadline reached during top-up.
    Initial sub-batch: 2 valid, 1 invalid (2 persisted).
    Top-up phase is reached, but remaining cumulative time budget is <= 10s.
    Top-up loop aborts gracefully before dispatching provider call.
    Initial 2 questions preserved intact; response status='partial'.
    """
    _seed_topic_and_document(isolated_db, "top_s14", "Greedy Algorithms")
    service = QuestionGenerationService(database=isolated_db)

    initial_q = [
        _valid_java_question("Activity Selection", "actSel", "1"),
        _invalid_java_question("Broken Activity"),
        _valid_java_question("Huffman Coding", "huffman", "2")
    ]

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True
    mock_provider.generate_questions.return_value = ProviderResult(
        success=True, questions=initial_q, provider_name="gemini", model_identifier="gemini-3.8-flash"
    )
    service.gemini_provider = mock_provider

    # Simulate deadline expiring right after sub-batch 1
    call_counts = {"count": 0}
    orig_perf = time.perf_counter

    def _simulated_perf():
        call_counts["count"] += 1
        if call_counts["count"] > 3:
            # Report 175s elapsed out of 180s budget (remaining budget = 5s <= 10s)
            return orig_perf() + 175.0
        return orig_perf()

    monkeypatch.setattr(time, "perf_counter", _simulated_perf)

    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=["top_s14"],
        difficulty="intermediate",
        target_count=3,
        provider_mode="cloud_ai",
        cloud_consent=True
    )
    resp = service.generate_questions(req)

    assert resp.status == "partial"
    assert resp.is_partial is True
    assert resp.persisted_count == 2
    assert resp.remaining_count == 1
    assert resp.received_count == 3
    assert resp.validated_count == 2
    assert resp.rejected_count == 1
    assert resp.provider_attempt_count == 1  # Top-up was aborted before dispatch

    cur = isolated_db.get_connection().execute("SELECT count(*) FROM questions WHERE topic_id = 'top_s14';")
    assert cur.fetchone()[0] == 2


# =============================================================================
# SCENARIO 15: More Candidates Returned Than Requested Capped at Target
# =============================================================================
def test_scenario_15_more_candidates_returned_than_requested_capped_at_target(isolated_db: Database):
    """
    Scenario 15: More candidates returned than requested.
    Target: 3. Provider returns 5 valid questions.
    Service caps persistence at target_count (3).
    Accounting: persisted_count=3, remaining_count=0, status='completed'.
    Database contains exactly 3 questions.
    """
    _seed_topic_and_document(isolated_db, "top_s15", "Backtracking")
    service = QuestionGenerationService(database=isolated_db)

    five_q = [
        _valid_java_question("N Queens", "nQueens", "1"),
        _valid_java_question("Sudoku Solver", "sudoku", "2"),
        _valid_java_question("Rat in Maze", "ratMaze", "3"),
        _valid_java_question("Word Search", "wordSearch", "4"),
        _valid_java_question("Subset Sum", "subsetSum", "5")
    ]

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True
    mock_provider.generate_questions.return_value = ProviderResult(
        success=True, questions=five_q, provider_name="gemini", model_identifier="gemini-3.8-flash"
    )
    service.gemini_provider = mock_provider

    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=["top_s15"],
        difficulty="intermediate",
        target_count=3,
        provider_mode="cloud_ai",
        cloud_consent=True
    )
    resp = service.generate_questions(req)

    assert resp.status == "completed"
    assert resp.persisted_count == 3
    assert resp.remaining_count == 0
    assert resp.total_generated == 3
    assert len(resp.questions) == 3

    cur = isolated_db.get_connection().execute("SELECT count(*) FROM questions WHERE topic_id = 'top_s15';")
    assert cur.fetchone()[0] == 3


# =============================================================================
# SCENARIO 16: Exact Reconciliation of All Request Counters
# =============================================================================
def test_scenario_16_exact_reconciliation_of_all_request_counters(isolated_db: Database):
    """
    Scenario 16: Exact mathematical reconciliation across all request counters.
    Invariants:
      1. received_count == validated_count + rejected_count + duplicate_count
      2. persisted_count + remaining_count == requested_count
    Tested through a comprehensive multi-stage execution with initial sub-batches,
    validation rejections, duplicates, top-up, and persistence.
    """
    _seed_topic_and_document(isolated_db, "top_s16", "Graph Traversals")
    service = QuestionGenerationService(database=isolated_db)

    q_bfs = _valid_java_question("Breadth First Search", "bfs", "1", statement="Detailed algorithmic problem statement for BFS.")
    q_dfs = _valid_java_question("Depth First Search", "dfs", "2", statement="Detailed algorithmic problem statement for DFS.")
    q_broken = _invalid_java_question("Broken Graph Traversal")
    q_dijkstra = _valid_java_question("Dijkstra Algorithm", "dijkstra", "3", statement="Detailed algorithmic problem statement for Dijkstra.")
    q_bellman = _valid_java_question("Bellman Ford", "bellmanFord", "4", statement="Detailed algorithmic problem statement for Bellman Ford.")
    q_floyd = _valid_java_question("Floyd Warshall", "floydWarshall", "5", statement="Detailed algorithmic problem statement for Floyd Warshall.")

    # Sub-batch 1 (count 3): BFS (valid), Broken (invalid), DFS (valid)
    sb1 = [q_bfs, q_broken, q_dfs]
    # Sub-batch 2 (count 2): BFS (duplicate!), Dijkstra (valid)
    sb2 = [q_bfs, q_dijkstra]
    # Top-up attempt 1 (count 2): Bellman Ford (valid), Floyd Warshall (valid)
    top_up = [q_bellman, q_floyd]

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True

    def _gen(**kwargs):
        s_idx = kwargs.get("sub_batch_index", 1)
        if s_idx == 1:
            return ProviderResult(success=True, questions=sb1, provider_name="gemini", model_identifier="gemini-3.8-flash")
        elif s_idx == 2:
            return ProviderResult(success=True, questions=sb2, provider_name="gemini", model_identifier="gemini-3.8-flash")
        else:
            return ProviderResult(success=True, questions=top_up, provider_name="gemini", model_identifier="gemini-3.8-flash")

    mock_provider.generate_questions.side_effect = _gen
    service.gemini_provider = mock_provider

    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=["top_s16"],
        difficulty="intermediate",
        target_count=5,
        provider_mode="cloud_ai",
        cloud_consent=True
    )
    resp = service.generate_questions(req)

    # Invariant 1: received_count == validated_count + rejected_count + duplicate_count
    assert resp.received_count == resp.validated_count + resp.rejected_count + resp.duplicate_count
    # Invariant 2: persisted_count + remaining_count == requested_count
    assert resp.persisted_count + resp.remaining_count == resp.requested_count

    # Exact breakdown verification:
    # Received: 3 (sb1) + 2 (sb2) + 2 (top_up) = 7
    assert resp.received_count == 7
    # Validated: BFS (sb1), DFS (sb1), Dijkstra (sb2), Bellman (top), Floyd (top) = 5
    assert resp.validated_count == 5
    # Rejected: Broken (sb1) = 1
    assert resp.rejected_count == 1
    # Duplicate: BFS (sb2) = 1
    assert resp.duplicate_count == 1
    # Persisted: 5
    assert resp.persisted_count == 5
    # Remaining: 0
    assert resp.remaining_count == 0
    # Requested: 5
    assert resp.requested_count == 5
    assert resp.status == "completed"
    assert resp.is_partial is False

    cur = isolated_db.get_connection().execute("SELECT count(*) FROM questions WHERE topic_id = 'top_s16';")
    assert cur.fetchone()[0] == 5


# =============================================================================
# SCENARIO 17: All Initial Candidates Invalid, Followed by Successful Top-Up
# =============================================================================
def test_scenario_17_all_initial_candidates_invalid_followed_by_successful_top_up(isolated_db: Database):
    """
    Scenario 17: All initial candidates invalid, followed by successful top-up.
    Target: 2 questions.
    Initial sub-batch: 2 invalid Java candidates (syntax/compilation failure).
    Service catches QuestionValidationError, records 2 rejected, persists 0,
    and triggers bounded top-up for 2 missing questions.
    Top-up attempt 1: 2 valid Java candidates.
    Outcome: generation succeeds, persists exactly 2 questions, completes cleanly.
    Accounting: requested=2, received=4, validated=2, rejected=2, duplicate=0, persisted=2, remaining=0.
    """
    _seed_topic_and_document(isolated_db, "top_s17", "Shortest Path Algorithms")
    service = QuestionGenerationService(database=isolated_db)

    sb1_invalid = [
        _invalid_java_question("Broken Dijkstra 1"),
        _invalid_java_question("Broken Dijkstra 2")
    ]
    top_up_valid = [
        _valid_java_question("Valid Dijkstra", "dijkstra", "1"),
        _valid_java_question("Valid Bellman", "bellman", "2")
    ]

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True
    mock_provider.generate_questions.side_effect = [
        ProviderResult(success=True, questions=sb1_invalid, provider_name="gemini", model_identifier="gemini-3.8-flash"),
        ProviderResult(success=True, questions=top_up_valid, provider_name="gemini", model_identifier="gemini-3.8-flash")
    ]
    service.gemini_provider = mock_provider

    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=["top_s17"],
        difficulty="intermediate",
        target_count=2,
        provider_mode="cloud_ai",
        cloud_consent=True
    )
    resp = service.generate_questions(req)

    assert resp.status == "completed"
    assert resp.is_partial is False
    assert resp.requested_count == 2
    assert resp.persisted_count == 2
    assert resp.remaining_count == 0
    assert resp.received_count == 4  # 2 invalid initial + 2 valid top-up
    assert resp.validated_count == 2
    assert resp.rejected_count == 2
    assert resp.duplicate_count == 0
    assert resp.provider_attempt_count == 2

    cur = isolated_db.get_connection().execute("SELECT count(*) FROM questions WHERE topic_id = 'top_s17';")
    assert cur.fetchone()[0] == 2


# =============================================================================
# SCENARIO 18: All Initial Candidates Invalid, Followed by Unsuccessful Top-Up
# =============================================================================
def test_scenario_18_all_initial_candidates_invalid_followed_by_unsuccessful_top_up(isolated_db: Database):
    """
    Scenario 18: All initial candidates invalid, followed by unsuccessful top-up.
    Target: 2 questions.
    Initial sub-batch: 2 invalid Java candidates.
    Top-up attempt 1: 2 invalid candidates.
    Top-up attempt 2: 2 invalid candidates.
    Max top-up attempts (2) reached.
    Outcome: Service cleanly raises QuestionValidationError, persists 0 questions.
    Honest failure reported to student.
    """
    _seed_topic_and_document(isolated_db, "top_s18", "Network Flow Algorithms")
    service = QuestionGenerationService(database=isolated_db)

    invalid_pair_1 = [_invalid_java_question("Broken Flow 1"), _invalid_java_question("Broken Flow 2")]
    invalid_pair_2 = [_invalid_java_question("Broken Flow 3"), _invalid_java_question("Broken Flow 4")]
    invalid_pair_3 = [_invalid_java_question("Broken Flow 5"), _invalid_java_question("Broken Flow 6")]

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True
    mock_provider.generate_questions.side_effect = [
        ProviderResult(success=True, questions=invalid_pair_1, provider_name="gemini", model_identifier="gemini-3.8-flash"),
        ProviderResult(success=True, questions=invalid_pair_2, provider_name="gemini", model_identifier="gemini-3.8-flash"),
        ProviderResult(success=True, questions=invalid_pair_3, provider_name="gemini", model_identifier="gemini-3.8-flash")
    ]
    service.gemini_provider = mock_provider

    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=["top_s18"],
        difficulty="intermediate",
        target_count=2,
        provider_mode="cloud_ai",
        cloud_consent=True
    )

    with pytest.raises(QuestionValidationError) as exc_info:
        service.generate_questions(req)

    assert "Java compilation error" in str(exc_info.value)
    cur = isolated_db.get_connection().execute("SELECT count(*) FROM questions WHERE topic_id = 'top_s18';")
    assert cur.fetchone()[0] == 0


# =============================================================================
# SCENARIO 19: All Initial Candidates Invalid, Followed by Timeout or Quota Exhaustion
# =============================================================================
def test_scenario_19_all_initial_candidates_invalid_followed_by_timeout_or_quota_exhaustion(isolated_db: Database):
    """
    Scenario 19: All initial candidates invalid, followed by provider failure during top-up.
    Part A: Provider times out (504) during top-up -> raises GenerationTimeoutError, persists 0.
    Part B: Provider quota exhausted (429) during top-up -> raises QuotaExceededError, persists 0.
    """
    _seed_topic_and_document(isolated_db, "top_s19_timeout", "Convex Hull")
    _seed_topic_and_document(isolated_db, "top_s19_quota", "Convex Hull Quota")
    service = QuestionGenerationService(database=isolated_db)

    invalid_pair = [_invalid_java_question("Broken Hull 1"), _invalid_java_question("Broken Hull 2")]

    # --- Part A: Timeout during top-up ---
    mock_timeout_provider = MagicMock()
    mock_timeout_provider.is_available.return_value = True
    mock_timeout_provider.generate_questions.side_effect = [
        ProviderResult(success=True, questions=invalid_pair, provider_name="gemini", model_identifier="gemini-3.8-flash"),
        ProviderResult(success=False, is_timeout=True, http_status=504, error_message="Gemini API timeout during top-up", provider_name="gemini", model_identifier="gemini-3.8-flash")
    ]
    service.gemini_provider = mock_timeout_provider

    req_timeout = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=["top_s19_timeout"],
        difficulty="intermediate",
        target_count=2,
        provider_mode="cloud_ai",
        cloud_consent=True
    )

    with pytest.raises(GenerationTimeoutError) as exc_t:
        service.generate_questions(req_timeout)

    assert "timeout" in str(exc_t.value).lower()
    cur = isolated_db.get_connection().execute("SELECT count(*) FROM questions WHERE topic_id = 'top_s19_timeout';")
    assert cur.fetchone()[0] == 0

    # --- Part B: Quota exceeded during top-up ---
    mock_quota_provider = MagicMock()
    mock_quota_provider.is_available.return_value = True
    mock_quota_provider.generate_questions.side_effect = [
        ProviderResult(success=True, questions=invalid_pair, provider_name="gemini", model_identifier="gemini-3.8-flash"),
        ProviderResult(success=False, is_quota_error=True, http_status=429, error_message="Daily provider quota exhausted", provider_name="gemini", model_identifier="gemini-3.8-flash")
    ]
    service.gemini_provider = mock_quota_provider

    req_quota = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=["top_s19_quota"],
        difficulty="intermediate",
        target_count=2,
        provider_mode="cloud_ai",
        cloud_consent=True
    )

    with pytest.raises(QuotaExceededError) as exc_q:
        service.generate_questions(req_quota)

    assert "quota" in str(exc_q.value).lower()
    cur = isolated_db.get_connection().execute("SELECT count(*) FROM questions WHERE topic_id = 'top_s19_quota';")
    assert cur.fetchone()[0] == 0


# =============================================================================
# SCENARIO 20: Quota Accounting Model — Top-Level Reservation with Cumulative Tokens
# =============================================================================
def test_scenario_20_quota_accounting_model_top_level_reservation_with_cumulative_tokens(isolated_db: Database):
    """
    Scenario 20: Quota accounting model verification.
    Target: 5 questions (sub-batches [3, 2]).
    Sub-batch 1: 3 valid questions (prompt_tokens=100, completion_tokens=150).
    Sub-batch 2: 1 valid, 1 invalid (prompt_tokens=80, completion_tokens=120).
    Top-up attempt 1: 1 valid question (prompt_tokens=50, completion_tokens=70).
    Verifies:
      1. Exactly 1 ledger row is created for the top-level generation request (1 quota reservation slot).
      2. Cumulative tokens correctly sum all outbound HTTP provider operations:
         prompt_tokens = 100 + 80 + 50 = 230
         completion_tokens = 150 + 120 + 70 = 340
         total_tokens = 570
      3. Provider attempt count reflects all 3 outbound operations (provider_attempt_count = 3).
      4. Database has 5 questions committed.
    """
    _seed_topic_and_document(isolated_db, "top_s20", "Computational Geometry")
    service = QuestionGenerationService(database=isolated_db)

    sb1_q = [
        _valid_java_question("Point In Polygon", "ptInPoly", "1"),
        _valid_java_question("Line Intersection", "lineInt", "2"),
        _valid_java_question("Closest Pair", "closestPair", "3")
    ]
    sb2_q = [
        _valid_java_question("Convex Polygon", "cvxPoly", "4"),
        _invalid_java_question("Broken Geometry")
    ]
    top_up_q = [
        _valid_java_question("Polygon Area", "polyArea", "5")
    ]

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True
    mock_provider.generate_questions.side_effect = [
        ProviderResult(success=True, questions=sb1_q, prompt_tokens=100, completion_tokens=150, provider_name="gemini", model_identifier="gemini-3.8-flash"),
        ProviderResult(success=True, questions=sb2_q, prompt_tokens=80, completion_tokens=120, provider_name="gemini", model_identifier="gemini-3.8-flash"),
        ProviderResult(success=True, questions=top_up_q, prompt_tokens=50, completion_tokens=70, provider_name="gemini", model_identifier="gemini-3.8-flash")
    ]
    service.gemini_provider = mock_provider

    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=["top_s20"],
        difficulty="intermediate",
        target_count=5,
        provider_mode="cloud_ai",
        cloud_consent=True
    )
    resp = service.generate_questions(req)

    assert resp.status == "completed"
    assert resp.is_partial is False
    assert resp.persisted_count == 5
    assert resp.remaining_count == 0
    assert resp.provider_attempt_count == 3

    # Inspect api_usage_ledger in database
    conn = isolated_db.get_connection()
    ledger_rows = conn.execute(
        "SELECT id, prompt_tokens, completion_tokens, total_tokens, http_status, error_message FROM api_usage_ledger WHERE generation_batch_id = ?;",
        (resp.batch_id,)
    ).fetchall()

    # Invariant: Exactly 1 ledger entry per top-level generation request
    assert len(ledger_rows) == 1
    row = ledger_rows[0]
    rec_id, p_tok, c_tok, t_tok, status_code, err = row

    assert p_tok == 230  # 100 + 80 + 50
    assert c_tok == 340  # 150 + 120 + 70
    assert t_tok == 570  # 230 + 340
    assert status_code == 200
    assert err is None

    # Database contains 5 questions
    q_count = conn.execute("SELECT count(*) FROM questions WHERE topic_id = 'top_s20';").fetchone()[0]
    assert q_count == 5
