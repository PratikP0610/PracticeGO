import os
import json
import pytest
from pathlib import Path
from unittest.mock import MagicMock, patch

from app.database.connection import Database
from app.services.question_validator import QuestionValidator, question_validator
from app.services.providers.base import ProviderResult
from app.services.question_generation import (
    QuestionGenerationService,
    QuestionGenerationRequest,
    QuestionValidationError
)


@pytest.fixture
def isolated_db(tmp_path: Path):
    db_file = tmp_path / "validator_test.sqlite"
    db = Database(str(db_file))
    from app.database.migrations.runner import MigrationRunner
    from app.config import settings
    runner = MigrationRunner(db)
    runner.run_migrations(target_version=settings.max_authorized_migration)
    return db


# =============================================================================
# PART 1: Reference Solution Validation Tests (Items 1-6)
# =============================================================================

def test_reference_solution_collection_returning_method():
    """Item 1: Valid collection-returning method compiles and passes validation."""
    q = {
        "title": "Extract Evens",
        "problem_statement": "Extract even numbers into ArrayList.",
        "type": "coding",
        "starter_code": """
public class Solution {
    public ArrayList<Integer> extractEvenNumbers(int[] arr) {
        // TODO: student implementation
    }
}
""",
        "reference_solution": """
import java.util.ArrayList;

public class Solution {
    public ArrayList<Integer> extractEvenNumbers(int[] arr) {
        ArrayList<Integer> result = new ArrayList<>();
        if (arr == null) return result;
        for (int x : arr) {
            if (x % 2 == 0) result.add(x);
        }
        return result;
    }
}
""",
        "test_cases": [{"input": "[1, 2, 3, 4]", "expected_output": "[2, 4]"}]
    }
    report = question_validator.validate_java_question(q)
    assert report.is_valid is True
    assert report.structural_status == "valid"
    assert len(report.structural_errors) == 0


def test_reference_solution_primitive_returning_method():
    """Item 2: Valid primitive-returning method compiles and passes validation."""
    q = {
        "title": "Count Evens",
        "problem_statement": "Count how many even integers exist in the array.",
        "type": "coding",
        "starter_code": """
public class Solution {
    public int countEvens(int[] arr) {
        // TODO
    }
}
""",
        "reference_solution": """
public class Solution {
    public int countEvens(int[] arr) {
        if (arr == null) return 0;
        int count = 0;
        for (int x : arr) {
            if (x % 2 == 0) count++;
        }
        return count;
    }
}
""",
        "test_cases": [{"input": "[1, 2, 4]", "expected_output": "2"}]
    }
    report = question_validator.validate_java_question(q)
    assert report.is_valid is True
    assert report.structural_status == "valid"


def test_reference_solution_void_method():
    """Item 3: Valid void method compiles and passes validation."""
    q = {
        "title": "In-place Reverse",
        "problem_statement": "Reverse the array in place.",
        "type": "coding",
        "starter_code": """
public class Solution {
    public void reverse(int[] arr) {
        // TODO
    }
}
""",
        "reference_solution": """
public class Solution {
    public void reverse(int[] arr) {
        if (arr == null) return;
        int i = 0, j = arr.length - 1;
        while (i < j) {
            int tmp = arr[i];
            arr[i] = arr[j];
            arr[j] = tmp;
            i++;
            j--;
        }
    }
}
""",
        "test_cases": [{"input": "[1, 2, 3]", "expected_output": "[3, 2, 1]"}]
    }
    report = question_validator.validate_java_question(q)
    assert report.is_valid is True
    assert report.structural_status == "valid"


def test_reference_solution_standard_collection_imports():
    """Item 4: Standard collections (List, Map, Set, Arrays) resolve cleanly."""
    q = {
        "title": "Map Frequencies",
        "problem_statement": "Count character frequencies into a Map.",
        "type": "coding",
        "starter_code": """
public class Solution {
    public Map<Character, Integer> getFrequencies(String s) {
        // Student writes code
    }
}
""",
        "reference_solution": """
public class Solution {
    public Map<Character, Integer> getFrequencies(String s) {
        Map<Character, Integer> freq = new HashMap<>();
        if (s == null) return freq;
        for (char c : s.toCharArray()) {
            freq.put(c, freq.getOrDefault(c, 0) + 1);
        }
        return freq;
    }
}
""",
        "test_cases": [{"input": "\"aba\"", "expected_output": "{a:2, b:1}"}]
    }
    report = question_validator.validate_java_question(q)
    assert report.is_valid is True
    assert report.structural_status == "valid"


def test_reference_solution_invalid_syntax_rejected():
    """Item 5: Invalid Java in reference solution is strictly rejected."""
    q = {
        "title": "Broken Reference Solution",
        "problem_statement": "Implement search.",
        "type": "coding",
        "starter_code": """
public class Solution {
    public int search(int[] arr) {
        return 0;
    }
}
""",
        "reference_solution": """
public class Solution {
    public int search(int[] arr) {
        return arr[0] // missing semicolon
    }
}
""",
        "test_cases": [{"input": "[1]", "expected_output": "1"}]
    }
    report = question_validator.validate_java_question(q)
    assert report.is_valid is False
    assert any("Java compilation error in reference solution" in err for err in report.structural_errors)


def test_reference_solution_missing_or_empty_rejected():
    """Item 6: Missing or whitespace-only reference solution is rejected."""
    q_missing = {
        "title": "No Ref",
        "problem_statement": "Implement search.",
        "type": "coding",
        "starter_code": "public class Solution { public int search(int[] arr) { return 0; } }",
        "test_cases": [{"input": "[1]", "expected_output": "1"}]
    }
    rep_missing = question_validator.validate_java_question(q_missing)
    assert rep_missing.is_valid is False
    assert any("Reference solution is missing or empty" in err for err in rep_missing.structural_errors)

    q_empty = {
        "title": "Empty Ref",
        "problem_statement": "Implement search.",
        "type": "coding",
        "starter_code": "public class Solution { public int search(int[] arr) { return 0; } }",
        "reference_solution": "   ",
        "test_cases": [{"input": "[1]", "expected_output": "1"}]
    }
    rep_empty = question_validator.validate_java_question(q_empty)
    assert rep_empty.is_valid is False
    assert any("Reference solution is missing or empty" in err for err in rep_empty.structural_errors)


# =============================================================================
# PART 2: Student Starter Code Validation Tests (Items 7-12)
# =============================================================================

def test_starter_code_incomplete_non_void_method_passes():
    """Item 7: Incomplete non-void starter method passes structural validation."""
    # This exactly reproduces the original failing question from the owner's manual test
    q = {
        "title": "Extract Even Numbers into ArrayList",
        "problem_statement": "Given an array arr[] of integers, return an ArrayList containing all the even numbers.",
        "type": "coding",
        "starter_code": """
import java.util.ArrayList;

public class Solution {
    // Method to extract even numbers into an ArrayList
    public ArrayList<Integer> extractEvenNumbers(int[] arr) {
        // Write your code here
    }
}
""",
        "reference_solution": """
import java.util.ArrayList;

public class Solution {
    public ArrayList<Integer> extractEvenNumbers(int[] arr) {
        ArrayList<Integer> result = new ArrayList<>();
        if (arr == null) return result;
        for (int num : arr) {
            if (num % 2 == 0) result.add(num);
        }
        return result;
    }
}
""",
        "test_cases": [{"input": "[1, 2, 3, 4]", "expected_output": "[2, 4]"}]
    }
    report = question_validator.validate_java_question(q)
    assert report.is_valid is True
    assert report.structural_status == "valid"
    assert len(report.structural_errors) == 0


def test_starter_code_mismatched_method_signature_rejected():
    """Item 8: Starter method with mismatched signature is rejected."""
    # Method name mismatch
    q_name_mismatch = {
        "title": "Mismatch Name",
        "problem_statement": "Solve it.",
        "type": "coding",
        "starter_code": "public class Solution { public int wrongName(int[] arr) { return 0; } }",
        "reference_solution": "public class Solution { public int correctName(int[] arr) { return 0; } }",
        "test_cases": [{"input": "[1]", "expected_output": "0"}]
    }
    rep1 = question_validator.validate_java_question(q_name_mismatch)
    assert rep1.is_valid is False
    assert any("Starter code does not contain required method 'correctName'" in err for err in rep1.structural_errors)

    # Parameter count mismatch
    q_param_mismatch = {
        "title": "Mismatch Param Count",
        "problem_statement": "Solve it.",
        "type": "coding",
        "starter_code": "public class Solution { public int search(int[] arr) { return 0; } }",
        "reference_solution": "public class Solution { public int search(int[] arr, int target) { return 0; } }",
        "test_cases": [{"input": "[1], 0", "expected_output": "0"}]
    }
    rep2 = question_validator.validate_java_question(q_param_mismatch)
    assert rep2.is_valid is False
    assert any("parameter(s), but reference solution expects" in err for err in rep2.structural_errors)

    # Return type mismatch
    q_ret_mismatch = {
        "title": "Mismatch Return Type",
        "problem_statement": "Solve it.",
        "type": "coding",
        "starter_code": "public class Solution { public long compute(int n) { return 0L; } }",
        "reference_solution": "public class Solution { public int compute(int n) { return 0; } }",
        "test_cases": [{"input": "5", "expected_output": "0"}]
    }
    rep3 = question_validator.validate_java_question(q_ret_mismatch)
    assert rep3.is_valid is False
    assert any("returns 'long', but reference solution returns 'int'" in err for err in rep3.structural_errors)


def test_starter_code_malformed_syntax_rejected():
    """Item 9: Genuine syntax error in starter code is strictly rejected."""
    q_broken_syntax = {
        "title": "Broken Syntax in Starter",
        "problem_statement": "Implement binary search.",
        "type": "coding",
        "starter_code": "public class Solution { public int search(int[] arr, int target) { return arr[0] } }", # missing semicolon
        "reference_solution": "public class Solution { public int search(int[] arr, int target) { return arr[0]; } }",
        "test_cases": [{"input": "[1], 0", "expected_output": "0"}]
    }
    rep = question_validator.validate_java_question(q_broken_syntax)
    assert rep.is_valid is False
    assert any("Java compilation error in starter code" in err for err in rep.structural_errors)


def test_starter_code_required_imports_and_class_structure_checked():
    """Item 10: Missing class or unknown types in starter code are detected."""
    q_unknown_type = {
        "title": "Unknown Type in Starter",
        "problem_statement": "Implement processor.",
        "type": "coding",
        "starter_code": "public class Solution { public NonExistentType process(int[] arr) { } }",
        "reference_solution": "public class Solution { public NonExistentType process(int[] arr) { return null; } }",
        "test_cases": [{"input": "[1]", "expected_output": "null"}]
    }
    rep = question_validator.validate_java_question(q_unknown_type)
    assert rep.is_valid is False
    assert any("cannot find symbol" in err.lower() for err in rep.structural_errors)


def test_starter_code_safe_placeholder_compilation_succeeds():
    """Item 11: Safe placeholder compilation allows javac to verify incomplete non-void methods."""
    raw_stub = """
public class Solution {
    public double computeArea(double radius) {
        // Student will implement this later
    }
}
"""
    # Raw stub has no return and fails javac
    ok_raw, err_raw = question_validator._check_java_syntax(raw_stub)
    assert ok_raw is False
    assert "missing return statement" in err_raw

    # Injected placeholder code succeeds
    injected = question_validator._inject_placeholder_for_incomplete_methods(raw_stub)
    ok_injected, err_injected = question_validator._check_java_syntax(injected)
    assert ok_injected is True
    assert err_injected == ""


def test_starter_code_template_preserved_in_question_object():
    """Item 12: Question object starter_code remains untouched (not mutated to placeholder)."""
    original_starter = """
public class Solution {
    public ArrayList<Integer> extractEvenNumbers(int[] arr) {
        // Write your code here
    }
}
"""
    q = {
        "title": "Preserve Starter",
        "problem_statement": "Extract evens.",
        "type": "coding",
        "starter_code": original_starter,
        "reference_solution": """
public class Solution {
    public ArrayList<Integer> extractEvenNumbers(int[] arr) {
        return new ArrayList<Integer>();
    }
}
""",
        "test_cases": [{"input": "[1]", "expected_output": "[]"}]
    }
    report = question_validator.validate_java_question(q)
    assert report.is_valid is True
    # The starter code in the question dictionary must remain identical
    assert q["starter_code"] == original_starter
    assert "throw new UnsupportedOperationException" not in q["starter_code"]


# =============================================================================
# PART 3: Persistence & Pipeline Integration Tests (Items 13-16)
# =============================================================================

def test_persistence_valid_question_persists_as_pending_review(isolated_db: Database):
    """Item 13: Valid question persists to database with verification_status='pending_review'."""
    service = QuestionGenerationService(database=isolated_db)

    # Seed topic and document
    conn = isolated_db.get_connection()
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

    # Mock provider returning the exact structure that failed in manual test
    mock_questions = [{
        "title": "Extract Even Numbers into ArrayList",
        "problem_statement": "Given an array arr[] of integers, return an ArrayList containing all the even numbers.",
        "type": "coding",
        "difficulty": "intermediate",
        "starter_code": """
public class Solution {
    public ArrayList<Integer> extractEvenNumbers(int[] arr) {
        // Write your code here
    }
}
""",
        "reference_solution": """
import java.util.ArrayList;

public class Solution {
    public ArrayList<Integer> extractEvenNumbers(int[] arr) {
        ArrayList<Integer> result = new ArrayList<>();
        if (arr == null) return result;
        for (int num : arr) {
            if (num % 2 == 0) result.add(num);
        }
        return result;
    }
}
""",
        "test_cases": [{"input": "[1, 2, 3, 4]", "expected_output": "[2, 4]"}]
    }]

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True
    result = ProviderResult(
        success=True,
        questions=mock_questions,
        provider_name="gemini",
        model_identifier="gemini-3.8-flash",
        prompt_tokens=445,
        completion_tokens=711,
        latency_ms=1500,
        http_status=200
    )
    mock_provider.generate_questions.return_value = result
    mock_provider.generate_questions_sub_batch.return_value = result
    service.gemini_provider = mock_provider

    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=["top_arr"],
        target_count=1,
        difficulty="intermediate",
        provider_mode="cloud_ai",
        cloud_consent=True
    )

    resp = service.generate_questions(req)
    assert resp.successful_count == 1
    assert resp.failed_count == 0
    assert len(resp.questions) == 1

    # Verify database persistence with source provenance
    row = conn.execute("SELECT id, title, verification_status, provenance, provenance_note FROM questions WHERE topic_id = 'top_arr';").fetchone()
    assert row is not None
    assert row["title"] == "Extract Even Numbers into ArrayList"
    assert row["verification_status"] == "pending_review"
    assert row["provenance"] == "ai_generated"
    assert row["provenance_note"] is not None
    prov = json.loads(row["provenance_note"])
    assert prov.get("source_filename") == "ArrayList_1.pdf"
    assert prov.get("source_document_id") == "doc_arr"


def test_persistence_invalid_reference_solution_never_persists(isolated_db: Database):
    """Item 14: Invalid Java reference solution fails validation and never persists to database."""
    service = QuestionGenerationService(database=isolated_db)

    conn = isolated_db.get_connection()
    conn.execute(
        "INSERT OR REPLACE INTO topics (id, subject_id, title, created_at) VALUES ('top_broken', 'ips', 'Broken Topic', '2026-11-09T00:00:00Z');"
    )
    conn.execute(
        "INSERT OR REPLACE INTO documents (id, subject_id, filename, file_path, mime_type, file_size_bytes, created_at) VALUES ('doc_b', 'ips', 'Doc.pdf', '/tmp/b.pdf', 'application/pdf', 1024, '2026-11-09T00:00:00Z');"
    )
    conn.execute(
        "INSERT OR REPLACE INTO document_chunks (id, document_id, chunk_index, page_number, content, token_count, created_at) VALUES ('chk_b', 'doc_b', 1, 1, 'Snippet', 10, '2026-11-09T00:00:00Z');"
    )
    conn.execute(
        "INSERT OR REPLACE INTO document_topic_links (document_id, topic_id, relevance_score, source_snippet, source_pages) VALUES ('doc_b', 'top_broken', 0.9, 'Snippet', '[1]');"
    )
    conn.commit()

    mock_questions = [{
        "title": "Broken Solution Question",
        "problem_statement": "Broken.",
        "type": "coding",
        "difficulty": "intermediate",
        "starter_code": "public class Solution { public int solve() { } }",
        "reference_solution": "public class Solution { public int solve() { return 10 } }", # missing semicolon
        "test_cases": [{"input": "0", "expected_output": "10"}]
    }]

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True
    result = ProviderResult(
        success=True,
        questions=mock_questions,
        provider_name="gemini",
        model_identifier="gemini-3.8-flash",
        prompt_tokens=445,
        completion_tokens=711,
        latency_ms=1500,
        http_status=200
    )
    mock_provider.generate_questions.return_value = result
    mock_provider.generate_questions_sub_batch.return_value = result
    service.gemini_provider = mock_provider

    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=["top_broken"],
        target_count=1,
        difficulty="intermediate",
        provider_mode="cloud_ai",
        cloud_consent=True
    )

    with pytest.raises(QuestionValidationError) as exc_info:
        service.generate_questions(req)

    assert "Java compilation error in reference solution" in str(exc_info.value)

    # Verify zero rows persisted in questions or question_banks
    q_count = conn.execute("SELECT count(*) FROM questions WHERE topic_id = 'top_broken';").fetchone()[0]
    b_count = conn.execute("SELECT count(*) FROM question_banks WHERE topic_id = 'top_broken';").fetchone()[0]
    assert q_count == 0
    assert b_count == 0


def test_starter_validation_does_not_accidentally_reject_valid_questions():
    """Item 15: Various standard Java patterns pass validation without false positives."""
    # Pattern A: Multiple parameters and loops
    q_multi_param = {
        "title": "Two Sum Indices",
        "problem_statement": "Find two indices that sum to target.",
        "type": "coding",
        "starter_code": """
public class Solution {
    public int[] twoSum(int[] nums, int target) {
        // Write your code here
    }
}
""",
        "reference_solution": """
import java.util.HashMap;
import java.util.Map;

public class Solution {
    public int[] twoSum(int[] nums, int target) {
        Map<Integer, Integer> map = new HashMap<>();
        for (int i = 0; i < nums.length; i++) {
            int complement = target - nums[i];
            if (map.containsKey(complement)) {
                return new int[] { map.get(complement), i };
            }
            map.put(nums[i], i);
        }
        return new int[0];
    }
}
""",
        "test_cases": [{"input": "[2, 7, 11, 15], 9", "expected_output": "[0, 1]"}]
    }
    rep = question_validator.validate_java_question(q_multi_param)
    assert rep.is_valid is True

    # Pattern B: Method without class wrapper (snippet style)
    q_snippet = {
        "title": "Snippet Style",
        "problem_statement": "Compute maximum.",
        "type": "coding",
        "starter_code": """
public int max(int a, int b) {
    // TODO
}
""",
        "reference_solution": """
public int max(int a, int b) {
    return (a > b) ? a : b;
}
""",
        "test_cases": [{"input": "3, 5", "expected_output": "5"}]
    }
    rep2 = question_validator.validate_java_question(q_snippet)
    assert rep2.is_valid is True


def test_existing_java_generation_behavior_compatible(isolated_db: Database):
    """Item 16: Existing question generation pipelines remain fully compatible."""
    service = QuestionGenerationService(database=isolated_db)

    conn = isolated_db.get_connection()
    conn.execute(
        "INSERT OR REPLACE INTO topics (id, subject_id, title, created_at) VALUES ('top_compat', 'ips', 'Binary Search', '2026-11-09T00:00:00Z');"
    )
    conn.execute(
        "INSERT OR REPLACE INTO documents (id, subject_id, filename, file_path, mime_type, file_size_bytes, created_at) VALUES ('doc_compat', 'ips', 'BS.pdf', '/tmp/bs.pdf', 'application/pdf', 1024, '2026-11-09T00:00:00Z');"
    )
    conn.execute(
        "INSERT OR REPLACE INTO document_chunks (id, document_id, chunk_index, page_number, content, token_count, created_at) VALUES ('chk_c', 'doc_compat', 1, 1, 'Binary Search Content', 10, '2026-11-09T00:00:00Z');"
    )
    conn.execute(
        "INSERT OR REPLACE INTO document_topic_links (document_id, topic_id, relevance_score, source_snippet, source_pages) VALUES ('doc_compat', 'top_compat', 0.95, 'BS Content', '[1]');"
    )
    conn.commit()

    mock_questions = [{
        "title": "Binary Search",
        "problem_statement": "Search for target in sorted array.",
        "type": "coding",
        "difficulty": "intermediate",
        "starter_code": "public class Solution { public int search(int[] nums, int target) { return -1; } }",
        "reference_solution": """
public class Solution {
    public int search(int[] nums, int target) {
        int left = 0, right = nums.length - 1;
        while (left <= right) {
            int mid = left + (right - left) / 2;
            if (nums[mid] == target) return mid;
            if (nums[mid] < target) left = mid + 1;
            else right = mid - 1;
        }
        return -1;
    }
}
""",
        "test_cases": [{"input": "[-1, 0, 3, 5, 9, 12], 9", "expected_output": "4"}]
    }]

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True
    result = ProviderResult(
        success=True,
        questions=mock_questions,
        provider_name="gemini",
        model_identifier="gemini-3.8-flash",
        prompt_tokens=300,
        completion_tokens=500,
        latency_ms=1200,
        http_status=200
    )
    mock_provider.generate_questions.return_value = result
    mock_provider.generate_questions_sub_batch.return_value = result
    service.gemini_provider = mock_provider

    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=["top_compat"],
        target_count=1,
        difficulty="intermediate",
        provider_mode="cloud_ai",
        cloud_consent=True
    )

    resp = service.generate_questions(req)
    assert resp.successful_count == 1
    assert resp.failed_count == 0
    assert resp.questions[0].title == "Binary Search"
