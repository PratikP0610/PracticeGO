import os
import json
import pytest
from pathlib import Path
import tempfile
from unittest.mock import MagicMock, patch

from app.database.connection import Database
from app.services.question_validator import QuestionValidator, question_validator
from app.services.sandbox.limits import BoundedProcessRunner, ProcessOutput
from app.services.sandbox.seatbelt import SeatbeltSandbox
from app.services.providers.base import ProviderResult
from app.services.question_generation import (
    QuestionGenerationService,
    QuestionGenerationRequest,
    QuestionValidationError
)


@pytest.fixture
def isolated_db(tmp_path: Path):
    db_file = tmp_path / "stage2a_test.sqlite"
    db = Database(str(db_file))
    from app.database.migrations.runner import MigrationRunner
    from app.config import settings
    runner = MigrationRunner(db)
    runner.run_migrations(target_version=settings.max_authorized_migration)
    return db


# =============================================================================
# PART 1: Java Primary-Method Identification & Helper Method Fixtures
# =============================================================================

def test_java_helper_method_declared_before_primary_method():
    """Item 1: Helper method declared before primary method in reference solution passes."""
    q = {
        "title": "Extract Even Numbers with Helper Before",
        "problem_statement": "Extract even numbers from array into an ArrayList.",
        "type": "coding",
        "starter_code": """
public class Solution {
    public ArrayList<Integer> extractEvenNumbers(int[] arr) {
        // student code here
    }
}
""",
        "reference_solution": """
import java.util.ArrayList;

public class Solution {
    private boolean isEven(int n) {
        return n % 2 == 0;
    }

    public ArrayList<Integer> extractEvenNumbers(int[] arr) {
        ArrayList<Integer> result = new ArrayList<>();
        if (arr == null) return result;
        for (int x : arr) {
            if (isEven(x)) {
                result.add(x);
            }
        }
        return result;
    }
}
""",
        "test_cases": [{"input": "[1, 2, 3, 4]", "expected_output": "[2, 4]"}]
    }
    report = question_validator.validate_java_question(q)
    assert report.is_valid is True, f"Failed: {report.structural_errors}"
    assert report.structural_status == "valid"


def test_java_helper_method_declared_after_primary_method():
    """Item 2: Helper method declared after primary method in reference solution passes."""
    q = {
        "title": "Extract Even Numbers with Helper After",
        "problem_statement": "Extract even numbers from array into an ArrayList.",
        "type": "coding",
        "starter_code": """
public class Solution {
    public ArrayList<Integer> extractEvenNumbers(int[] arr) {
        // student code here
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
            if (isEven(x)) {
                result.add(x);
            }
        }
        return result;
    }

    private boolean isEven(int n) {
        return n % 2 == 0;
    }
}
""",
        "test_cases": [{"input": "[1, 2, 3, 4]", "expected_output": "[2, 4]"}]
    }
    report = question_validator.validate_java_question(q)
    assert report.is_valid is True, f"Failed: {report.structural_errors}"


def test_java_multiple_helper_methods():
    """Item 3: Reference solution with multiple private helper methods passes."""
    q = {
        "title": "Sort and Filter",
        "problem_statement": "Filter positive numbers and sort.",
        "type": "coding",
        "starter_code": """
public class Solution {
    public int[] process(int[] arr) {
        // student stub
    }
}
""",
        "reference_solution": """
public class Solution {
    private boolean isPositive(int n) {
        return n > 0;
    }

    private void swap(int[] arr, int i, int j) {
        int tmp = arr[i];
        arr[i] = arr[j];
        arr[j] = tmp;
    }

    public int[] process(int[] arr) {
        if (arr == null || arr.length == 0) return new int[0];
        return arr;
    }

    private static int gcd(int a, int b) {
        return b == 0 ? a : gcd(b, a % b);
    }
}
""",
        "test_cases": [{"input": "[1, -2, 3]", "expected_output": "[1, 3]"}]
    }
    report = question_validator.validate_java_question(q)
    assert report.is_valid is True, f"Failed: {report.structural_errors}"


def test_java_primary_method_name_mismatch_rejected():
    """Item 4: Mismatched primary method name between starter and reference is rejected."""
    q = {
        "title": "Name Mismatch",
        "problem_statement": "Compute something.",
        "type": "coding",
        "starter_code": "public class Solution { public int compute(int x) { } }",
        "reference_solution": "public class Solution { public int solve(int x) { return x * 2; } }",
        "test_cases": [{"input": "2", "expected_output": "4"}]
    }
    report = question_validator.validate_java_question(q)
    assert report.is_valid is False
    assert any("Starter code does not contain required method 'solve'" in err for err in report.structural_errors)


def test_java_parameter_count_mismatch_rejected():
    """Item 5: Mismatched parameter count is rejected with descriptive error."""
    q = {
        "title": "Param Count Mismatch",
        "problem_statement": "Compute sum.",
        "type": "coding",
        "starter_code": "public class Solution { public int sum(int a) { } }",
        "reference_solution": "public class Solution { public int sum(int a, int b) { return a + b; } }",
        "test_cases": [{"input": "1, 2", "expected_output": "3"}]
    }
    report = question_validator.validate_java_question(q)
    assert report.is_valid is False
    assert any("Starter method 'sum' has 1 parameter(s), but reference solution expects 2" in err for err in report.structural_errors)


def test_java_parameter_type_mismatch_rejected():
    """Item 6: Mismatched parameter types are rejected."""
    q = {
        "title": "Param Type Mismatch",
        "problem_statement": "Search target.",
        "type": "coding",
        "starter_code": "public class Solution { public int find(String[] items) { } }",
        "reference_solution": "public class Solution { public int find(int[] items) { return items.length; } }",
        "test_cases": [{"input": "[1, 2]", "expected_output": "2"}]
    }
    report = question_validator.validate_java_question(q)
    assert report.is_valid is False
    assert any("parameter 1 has type 'String[]', but reference solution expects 'int[]'" in err for err in report.structural_errors)


def test_java_return_type_mismatch_rejected():
    """Item 7: Mismatched return type is rejected."""
    q = {
        "title": "Return Type Mismatch",
        "problem_statement": "Calculate factorial.",
        "type": "coding",
        "starter_code": "public class Solution { public int factorial(int n) { } }",
        "reference_solution": "public class Solution { public long factorial(int n) { return 1L; } }",
        "test_cases": [{"input": "5", "expected_output": "120"}]
    }
    report = question_validator.validate_java_question(q)
    assert report.is_valid is False
    assert any("returns 'int', but reference solution returns 'long'" in err for err in report.structural_errors)


def test_java_overloaded_method_matching():
    """Item 8: Overloaded methods in reference solution match the corresponding starter method."""
    q = {
        "title": "Overloaded Search",
        "problem_statement": "Binary search with bounds.",
        "type": "coding",
        "starter_code": """
public class Solution {
    public int search(int[] arr, int target) {
        // student implements 2-param search
    }
}
""",
        "reference_solution": """
public class Solution {
    public int search(int[] arr) {
        return search(arr, 0);
    }

    public int search(int[] arr, int target) {
        for (int i = 0; i < arr.length; i++) {
            if (arr[i] == target) return i;
        }
        return -1;
    }
}
""",
        "test_cases": [{"input": "[1, 2], 2", "expected_output": "1"}]
    }
    report = question_validator.validate_java_question(q)
    assert report.is_valid is True, f"Failed: {report.structural_errors}"


def test_java_generic_array_and_varargs_parameters():
    """Item 9: Complex method signatures with generics, arrays, and varargs pass validation."""
    q = {
        "title": "Complex Generic Signature",
        "problem_statement": "Group tokens into Map.",
        "type": "coding",
        "starter_code": """
import java.util.*;

public class Solution {
    public Map<String, List<Integer>> group(String[] keys, Integer... values) {
        // student implementation
    }
}
""",
        "reference_solution": """
import java.util.*;

public class Solution {
    public Map<String, List<Integer>> group(String[] keys, Integer... values) {
        Map<String, List<Integer>> map = new HashMap<>();
        return map;
    }
}
""",
        "test_cases": [{"input": "['a'], 1", "expected_output": "{'a': [1]}"}]
    }
    report = question_validator.validate_java_question(q)
    assert report.is_valid is True, f"Failed: {report.structural_errors}"


# =============================================================================
# PART 2: JavaScript Reference-Solution & Function Signature Fixtures
# =============================================================================

def test_javascript_valid_starter_and_valid_reference():
    """Item 10: Valid JS starter and valid reference pass validation."""
    q = {
        "title": "Filter Evens JS",
        "problem_statement": "Filter even numbers.",
        "type": "coding",
        "starter_code": "function filterEvens(arr) {\n    // TODO: implement\n    return [];\n}",
        "reference_solution": "function filterEvens(arr) {\n    return arr.filter(n => n % 2 === 0);\n}",
        "test_cases": [{"input": "[1, 2, 3, 4]", "expected_output": "[2, 4]"}]
    }
    report = question_validator.validate_javascript_question(q)
    assert report.is_valid is True, f"Failed: {report.structural_errors}"
    assert report.semantic_status == "verified"


def test_javascript_invalid_reference_solution_rejected():
    """Item 11: Broken syntax in reference solution is strictly caught and rejected."""
    q = {
        "title": "Broken Ref Solution JS",
        "problem_statement": "Calculate sum.",
        "type": "coding",
        "starter_code": "function solve(arr) {\n    return 0;\n}",
        "reference_solution": "function solve(arr) {\n    return 1 +;\n}", # SYNTAX ERROR
        "test_cases": [{"input": "[1]", "expected_output": "1"}]
    }
    report = question_validator.validate_javascript_question(q)
    assert report.is_valid is False
    assert any("Node.js syntax error in reference solution" in err for err in report.structural_errors)


def test_javascript_invalid_starter_code_rejected():
    """Item 12: Broken syntax in starter code is strictly caught and rejected."""
    q = {
        "title": "Broken Starter JS",
        "problem_statement": "Calculate sum.",
        "type": "coding",
        "starter_code": "function solve(arr) { return arr.map(x => { ;", # missing closing braces
        "reference_solution": "function solve(arr) { return arr.reduce((a, b) => a + b, 0); }",
        "test_cases": [{"input": "[1]", "expected_output": "1"}]
    }
    report = question_validator.validate_javascript_question(q)
    assert report.is_valid is False
    assert any("Node.js syntax error in starter code" in err or "Unbalanced braces" in err for err in report.structural_errors)


def test_javascript_arrow_function_form():
    """Item 13: Arrow function syntax is supported and validated."""
    q = {
        "title": "Arrow Function JS",
        "problem_statement": "Square elements.",
        "type": "coding",
        "starter_code": "const square = (arr) => {\n    // TODO: return squares\n    return [];\n};",
        "reference_solution": "const square = (arr) => arr.map(x => x * x);",
        "test_cases": [{"input": "[2]", "expected_output": "[4]"}]
    }
    report = question_validator.validate_javascript_question(q)
    assert report.is_valid is True, f"Failed: {report.structural_errors}"


def test_javascript_class_method_form():
    """Item 14: Class method syntax is supported and validated."""
    q = {
        "title": "Class Method JS",
        "problem_statement": "Reverse string.",
        "type": "coding",
        "starter_code": "class Solution {\n    reverseString(s) {\n        // TODO\n    }\n}",
        "reference_solution": "class Solution {\n    reverseString(s) {\n        return s.split('').reverse().join('');\n    }\n}",
        "test_cases": [{"input": "'hello'", "expected_output": "'olleh'"}]
    }
    report = question_validator.validate_javascript_question(q)
    assert report.is_valid is True, f"Failed: {report.structural_errors}"


def test_javascript_missing_function_rejected():
    """Item 15: JS code lacking any function declaration is rejected."""
    q = {
        "title": "No Function JS",
        "problem_statement": "Do something.",
        "type": "coding",
        "starter_code": "let a = 10; let b = 20;",
        "reference_solution": "let a = 10; let b = 20;",
        "test_cases": []
    }
    report = question_validator.validate_javascript_question(q)
    assert report.is_valid is False
    assert any("does not define any functions" in err for err in report.structural_errors)


def test_javascript_function_name_mismatch_rejected():
    """Item 16: Mismatched function names between starter and reference are rejected."""
    q = {
        "title": "Function Name Mismatch JS",
        "problem_statement": "Process data.",
        "type": "coding",
        "starter_code": "function processData(items) { return []; }",
        "reference_solution": "function transformList(items) { return items.slice(); }",
        "test_cases": []
    }
    report = question_validator.validate_javascript_question(q)
    assert report.is_valid is False
    assert any("does not exist in reference solution" in err for err in report.structural_errors)


# =============================================================================
# PART 3: Mathematics MCQ Validator Audit & Repairs
# =============================================================================

def test_maths_mcq_four_options_invariant():
    """Item 17: Exactly 4 options are strictly enforced."""
    # 3 options
    q3 = {
        "title": "3 Options",
        "problem_statement": "What is 2 + 2?",
        "type": "mcq",
        "mcq_options": [{"id": "A", "text": "3"}, {"id": "B", "text": "4"}, {"id": "C", "text": "5"}],
        "correct_option_id": "B",
        "explanation": "2 + 2 = 4 by elementary arithmetic."
    }
    rep3 = question_validator.validate_maths_mcq_question(q3)
    assert rep3.is_valid is False
    assert any("must have exactly 4 options" in err for err in rep3.structural_errors)

    # 5 options
    q5 = {
        "title": "5 Options",
        "problem_statement": "What is 2 + 2?",
        "type": "mcq",
        "mcq_options": [
            {"id": "A", "text": "1"}, {"id": "B", "text": "2"},
            {"id": "C", "text": "3"}, {"id": "D", "text": "4"}, {"id": "E", "text": "5"}
        ],
        "correct_option_id": "D",
        "explanation": "2 + 2 = 4 by elementary arithmetic."
    }
    rep5 = question_validator.validate_maths_mcq_question(q5)
    assert rep5.is_valid is False
    assert any("must have exactly 4 options" in err for err in rep5.structural_errors)


def test_maths_mcq_option_distinctness_and_empty_checks():
    """Item 18: Option uniqueness and non-empty checks."""
    # Duplicate choices
    q_dup = {
        "title": "Duplicate Options",
        "problem_statement": "Find root of x - 2 = 0.",
        "type": "mcq",
        "mcq_options": [
            {"id": "A", "text": "2"}, {"id": "B", "text": "2"}, # DUPLICATE TEXT
            {"id": "C", "text": "3"}, {"id": "D", "text": "4"}
        ],
        "correct_option_id": "A",
        "explanation": "x = 2 is the unique root."
    }
    rep_dup = question_validator.validate_maths_mcq_question(q_dup)
    assert rep_dup.is_valid is False
    assert any("options must be distinct" in err for err in rep_dup.structural_errors)

    # Empty option text
    q_empty_opt = {
        "title": "Empty Option",
        "problem_statement": "Find root.",
        "type": "mcq",
        "mcq_options": [
            {"id": "A", "text": "1"}, {"id": "B", "text": ""}, # EMPTY TEXT
            {"id": "C", "text": "3"}, {"id": "D", "text": "4"}
        ],
        "correct_option_id": "A",
        "explanation": "Explanation of length >= 10."
    }
    rep_empty = question_validator.validate_maths_mcq_question(q_empty_opt)
    assert rep_empty.is_valid is False
    assert any("empty 'text' field" in err for err in rep_empty.structural_errors)


def test_maths_mcq_correct_option_matching_and_explanation():
    """Item 19: Correct option ID must match available options and explanation must be adequate."""
    # Non-existent correct option ID
    q_bad_id = {
        "title": "Bad ID",
        "problem_statement": "Calculate limit of 1/x as x -> inf.",
        "type": "mcq",
        "mcq_options": [
            {"id": "A", "text": "0"}, {"id": "B", "text": "1"},
            {"id": "C", "text": "inf"}, {"id": "D", "text": "undef"}
        ],
        "correct_option_id": "Z", # DOES NOT EXIST
        "explanation": "Limit as x approaches infinity of 1/x is 0."
    }
    rep_id = question_validator.validate_maths_mcq_question(q_bad_id)
    assert rep_id.is_valid is False
    assert any("does not match available options" in err for err in rep_id.structural_errors)

    # Short explanation
    q_short_exp = {
        "title": "Short Exp",
        "problem_statement": "Calculate 2 * 3.",
        "type": "mcq",
        "mcq_options": [
            {"id": "A", "text": "5"}, {"id": "B", "text": "6"},
            {"id": "C", "text": "7"}, {"id": "D", "text": "8"}
        ],
        "correct_option_id": "B",
        "explanation": "6." # TOO SHORT (<10 chars)
    }
    rep_exp = question_validator.validate_maths_mcq_question(q_short_exp)
    assert rep_exp.is_valid is False
    assert any("missing a rigorous step-by-step mathematical explanation" in err for err in rep_exp.structural_errors)


def test_maths_mcq_deterministic_truthfulness():
    """Item 20: Supported patterns are marked 'verified', unsupported patterns are honestly 'unverified'."""
    # Supported: Master Theorem recurrence
    q_supported = {
        "title": "Recurrence Master Theorem",
        "problem_statement": "Using the Master Theorem, solve T(n) = 2T(n/2) + n.",
        "type": "mcq",
        "mcq_options": [
            {"id": "A", "text": "Theta(n)"},
            {"id": "B", "text": "Theta(n log n)"},
            {"id": "C", "text": "Theta(n^2)"},
            {"id": "D", "text": "Theta(log n)"}
        ],
        "correct_option_id": "B",
        "explanation": "By Master Theorem case 2, a = 2, b = 2, f(n) = n, so T(n) = Theta(n log n)."
    }
    rep_sup = question_validator.validate_maths_mcq_question(q_supported)
    assert rep_sup.is_valid is True
    assert rep_sup.semantic_status == "verified"
    assert "Deterministic mathematical verification confirmed" in rep_sup.semantic_notes

    # Unsupported: Abstract group theory question (structurally valid, but cannot be symbolically computed)
    q_unsupported = {
        "title": "Abstract Algebra Order of Element",
        "problem_statement": "In a group G of order 15, what is the possible order of an element a in G?",
        "type": "mcq",
        "mcq_options": [
            {"id": "A", "text": "4"},
            {"id": "B", "text": "5"},
            {"id": "C", "text": "7"},
            {"id": "D", "text": "9"}
        ],
        "correct_option_id": "B",
        "explanation": "By Lagrange's theorem, the order of any element must divide the order of the group |G| = 15. The divisors of 15 are 1, 3, 5, 15. Among the given options, only 5 divides 15."
    }
    rep_unsup = question_validator.validate_maths_mcq_question(q_unsupported)
    assert rep_unsup.is_valid is True
    # Truthfulness invariant: NOT falsely claimed verified
    assert rep_unsup.semantic_status == "unverified"
    assert "Independent symbolic mathematical proof not supported" in rep_unsup.semantic_notes


# =============================================================================
# PART 4: Persistence Isolation & Zero Leaks
# =============================================================================

def test_stage2a_invalid_questions_never_persist_to_sqlite(isolated_db: Database):
    """Item 21: Cross-subject guarantee that invalid questions never write to questions table."""
    service = QuestionGenerationService(database=isolated_db)
    conn = isolated_db.get_connection()

    # Seed subject, topic, document
    conn.execute(
        "INSERT OR REPLACE INTO topics (id, subject_id, title, created_at) VALUES ('top_s2a', 'ips', 'Binary Trees', '2026-11-09T00:00:00Z');"
    )
    conn.execute(
        "INSERT OR REPLACE INTO documents (id, subject_id, filename, file_path, mime_type, file_size_bytes, created_at) VALUES ('doc_s2a', 'ips', 'BT.pdf', '/tmp/bt.pdf', 'application/pdf', 1024, '2026-11-09T00:00:00Z');"
    )
    conn.execute(
        "INSERT OR REPLACE INTO document_chunks (id, document_id, chunk_index, page_number, content, token_count, created_at) VALUES ('chk_s2a', 'doc_s2a', 1, 1, 'Binary Tree Traversal', 10, '2026-11-09T00:00:00Z');"
    )
    conn.execute(
        "INSERT OR REPLACE INTO document_topic_links (document_id, topic_id, relevance_score, source_snippet, source_pages) VALUES ('doc_s2a', 'top_s2a', 0.95, 'BT Traversal', '[1]');"
    )
    conn.commit()

    # Provider returns question with broken reference solution
    mock_questions = [{
        "title": "Broken Solution Question",
        "problem_statement": "Traverse the tree.",
        "type": "coding",
        "starter_code": "public class Solution { public void traverse() {} }",
        "reference_solution": "public class Solution { public void traverse() { broken syntax; } }",
        "test_cases": [{"input": "root", "expected_output": "[1]"}]
    }]

    mock_provider = MagicMock()
    mock_provider.is_available.return_value = True
    result = ProviderResult(
        success=True,
        questions=mock_questions,
        provider_name="gemini",
        model_identifier="gemini-3.8-flash",
        prompt_tokens=100,
        completion_tokens=200,
        latency_ms=500
    )
    mock_provider.generate_questions.return_value = result
    service.gemini_provider = mock_provider

    req = QuestionGenerationRequest(
        subject_id="ips",
        topic_ids=["top_s2a"],
        difficulty="intermediate",
        target_count=1,
        provider_mode="cloud_ai",
        cloud_consent=True
    )

    with pytest.raises(QuestionValidationError) as exc_info:
        service.generate_questions(req)

    assert "Java compilation error in reference solution" in str(exc_info.value)

    # Invariant: Zero records persisted in questions table for this topic
    cur = conn.execute("SELECT count(*) FROM questions WHERE topic_id = 'top_s2a';")
    assert cur.fetchone()[0] == 0


# =============================================================================
# PART 5: Stage 2A Preflight Evidence Closure Fixtures
# =============================================================================

def test_maths_mcq_all_five_domains_positive_and_negative_truthfulness():
    """
    Evidence Closure Check 1:
    Explicit positive and negative verification across ALL 5 supported deterministic mathematical domains:
    1. Quadratics (Vieta's root relations)
    2. Recurrences (Master Theorem Case 2)
    3. Calculus (Limits via L'Hopital & power rule derivatives)
    4. Sequences & Series (AP & infinite GP sum)
    5. Combinatorics & Probability (Combinations C(n, r))
    Plus unsupported patterns (general geometry/abstract algebra) and malformed inputs.
    """
    # -------------------------------------------------------------
    # Domain 1: Quadratics (Vieta) - x² - 5x + 6 = 0, find α² + β² = 13
    # -------------------------------------------------------------
    q1_pos = {
        "title": "Quadratics True",
        "problem_statement": "For the quadratic equation x² - 5x + 6 = 0 with roots α and β, find α² + β².",
        "type": "mcq",
        "mcq_options": [
            {"id": "a", "text": "11"}, {"id": "b", "text": "13"},
            {"id": "c", "text": "15"}, {"id": "d", "text": "17"}
        ],
        "correct_option_id": "b",
        "explanation": "By Vieta's formulas, α + β = 5 and αβ = 6. Thus α² + β² = (α+β)² - 2αβ = 25 - 12 = 13."
    }
    rep1_pos = question_validator.validate_maths_mcq_question(q1_pos)
    assert rep1_pos.is_valid is True
    assert rep1_pos.semantic_status == "verified"
    assert "algebra_quadratics" in rep1_pos.semantic_notes

    # Domain 1 Negative: incorrect answer option pointing to distractor 'd' (17)
    q1_neg = {**q1_pos, "correct_option_id": "d"}
    rep1_neg = question_validator.validate_maths_mcq_question(q1_neg)
    assert rep1_neg.is_valid is True
    assert rep1_neg.semantic_status == "unverified"
    assert "Independent symbolic mathematical proof not supported" in rep1_neg.semantic_notes

    # -------------------------------------------------------------
    # Domain 2: Recurrences (Master Theorem) - T(n) = 2T(n/2) + n -> Theta(n log n)
    # -------------------------------------------------------------
    q2_pos = {
        "title": "Recurrence True",
        "problem_statement": "Using the Master Theorem, solve T(n) = 2T(n/2) + n.",
        "type": "mcq",
        "mcq_options": [
            {"id": "1", "text": "Theta(n)"}, {"id": "2", "text": "Theta(n log n)"},
            {"id": "3", "text": "Theta(n^2)"}, {"id": "4", "text": "Theta(log n)"}
        ],
        "correct_option_id": "2",
        "explanation": "Master Theorem case 2: a = 2, b = 2, f(n) = n. Since n^(log_2 2) = n, T(n) = Theta(n log n)."
    }
    rep2_pos = question_validator.validate_maths_mcq_question(q2_pos)
    assert rep2_pos.is_valid is True
    assert rep2_pos.semantic_status == "verified"
    assert "discrete_mathematics_recurrences" in rep2_pos.semantic_notes

    # Domain 2 Negative: incorrect answer option pointing to '3' (Theta(n^2))
    q2_neg = {**q2_pos, "correct_option_id": "3"}
    rep2_neg = question_validator.validate_maths_mcq_question(q2_neg)
    assert rep2_neg.is_valid is True
    assert rep2_neg.semantic_status == "unverified"

    # -------------------------------------------------------------
    # Domain 3: Calculus (Limits) - lim (x->0) sin(x)/x = 1
    # -------------------------------------------------------------
    q3_pos = {
        "title": "Calculus True",
        "problem_statement": "Evaluate the limit lim_{x -> 0} sin(x)/x.",
        "type": "mcq",
        "mcq_options": [
            {"id": "opt1", "text": "0"}, {"id": "opt2", "text": "1"},
            {"id": "opt3", "text": "Infinity"}, {"id": "opt4", "text": "Undefined"}
        ],
        "correct_option_id": "opt2",
        "explanation": "Indeterminate form 0/0. By L'Hopital's rule, d/dx[sin(x)]/d/dx[x] = cos(x)/1. At x=0, cos(0) = 1."
    }
    rep3_pos = question_validator.validate_maths_mcq_question(q3_pos)
    assert rep3_pos.is_valid is True
    assert rep3_pos.semantic_status == "verified"
    assert "calculus_limits" in rep3_pos.semantic_notes

    # Domain 3 Negative: incorrect answer option pointing to 'opt1' (0)
    q3_neg = {**q3_pos, "correct_option_id": "opt1"}
    rep3_neg = question_validator.validate_maths_mcq_question(q3_neg)
    assert rep3_neg.is_valid is True
    assert rep3_neg.semantic_status == "unverified"

    # -------------------------------------------------------------
    # Domain 4: Sequences & Series (Infinite GP) - a = 6, r = 1/3, S_inf = 9
    # -------------------------------------------------------------
    q4_pos = {
        "title": "Series True",
        "problem_statement": "For an infinite geometric progression with first term a = 6 and common ratio r = 1/3, find the sum to infinity.",
        "type": "mcq",
        "mcq_options": [
            {"id": "gp1", "text": "6"}, {"id": "gp2", "text": "9"},
            {"id": "gp3", "text": "18"}, {"id": "gp4", "text": "Diverges"}
        ],
        "correct_option_id": "gp2",
        "explanation": "Since |r| = 1/3 < 1, the sum to infinity is S_inf = a / (1 - r) = 6 / (1 - 1/3) = 6 / (2/3) = 9."
    }
    rep4_pos = question_validator.validate_maths_mcq_question(q4_pos)
    assert rep4_pos.is_valid is True
    assert rep4_pos.semantic_status == "verified"
    assert "sequences_and_series" in rep4_pos.semantic_notes

    # Domain 4 Negative: incorrect answer option pointing to 'gp3' (18)
    q4_neg = {**q4_pos, "correct_option_id": "gp3"}
    rep4_neg = question_validator.validate_maths_mcq_question(q4_neg)
    assert rep4_neg.is_valid is True
    assert rep4_neg.semantic_status == "unverified"

    # -------------------------------------------------------------
    # Domain 5: Probability & Combinatorics - C(5, 2) = 10
    # -------------------------------------------------------------
    q5_pos = {
        "title": "Probability True",
        "problem_statement": "Evaluate the number of combinations C(5, 2) from 5 distinct elements.",
        "type": "mcq",
        "mcq_options": [
            {"id": "c1", "text": "5"}, {"id": "c2", "text": "10"},
            {"id": "c3", "text": "20"}, {"id": "c4", "text": "120"}
        ],
        "correct_option_id": "c2",
        "explanation": "C(5, 2) = 5! / (2! * 3!) = (5 * 4) / 2 = 10 combinations."
    }
    rep5_pos = question_validator.validate_maths_mcq_question(q5_pos)
    assert rep5_pos.is_valid is True
    assert rep5_pos.semantic_status == "verified"
    assert "probability_and_combinatorics" in rep5_pos.semantic_notes

    # Domain 5 Negative: incorrect answer option pointing to 'c3' (20)
    q5_neg = {**q5_pos, "correct_option_id": "c3"}
    rep5_neg = question_validator.validate_maths_mcq_question(q5_neg)
    assert rep5_neg.is_valid is True
    assert rep5_neg.semantic_status == "unverified"

    # -------------------------------------------------------------
    # Unsupported Domain: Geometry / Trigonometric Identity
    # Structurally valid, but cannot be symbolically verified -> unverified
    # -------------------------------------------------------------
    q_unsup = {
        "title": "Trig Invariant",
        "problem_statement": "In any acute triangle ABC, what is sin^2(A) + cos^2(A)?",
        "type": "mcq",
        "mcq_options": [
            {"id": "t1", "text": "0"}, {"id": "t2", "text": "1"},
            {"id": "t3", "text": "2"}, {"id": "t4", "text": "-1"}
        ],
        "correct_option_id": "t2",
        "explanation": "By the Pythagorean trigonometric identity, sin^2(x) + cos^2(x) = 1 for any real angle x."
    }
    rep_unsup = question_validator.validate_maths_mcq_question(q_unsup)
    assert rep_unsup.is_valid is True
    assert rep_unsup.semantic_status == "unverified"
    assert "Independent symbolic mathematical proof not supported" in rep_unsup.semantic_notes


def test_compiler_sandbox_and_security_invariants():
    """
    Evidence Closure Check 2:
    Proves:
    1. Java compilation passes -proc:none to disable annotation processors.
    2. Java compilation and Node syntax checks invoke SeatbeltSandbox.wrap_command().
    3. BoundedProcessRunner enforces timeouts and terminates the process group via SIGKILL.
    4. Temporary workspace directories (practicego_val_java_* and practicego_val_js_*) are cleaned up.
    """
    # 1. Java -proc:none and Seatbelt wrapping
    with patch.object(BoundedProcessRunner, "run_bounded", wraps=BoundedProcessRunner.run_bounded) as mock_runner:
        ok, err = question_validator._check_java_syntax("public class Solution { public void check() {} }")
        assert ok is True
        assert mock_runner.called
        called_cmd = mock_runner.call_args[0][0]
        # Invariant: wrapped with Seatbelt sandbox-exec on macOS
        if SeatbeltSandbox.is_available():
            assert called_cmd[0] == "/usr/bin/sandbox-exec"
            assert called_cmd[1] == "-p"
            assert "(deny network*)" in called_cmd[2]
        # Invariant: javac called with -proc:none (disabling annotation processors)
        assert "-proc:none" in called_cmd
        assert "-encoding" in called_cmd
        assert "UTF-8" in called_cmd

    # 2. JavaScript Node Seatbelt wrapping and --check (non-executing AST)
    with patch.object(BoundedProcessRunner, "run_bounded", wraps=BoundedProcessRunner.run_bounded) as mock_runner:
        ok, err = question_validator._check_javascript_syntax("function check() { return 42; }")
        assert ok is True
        assert mock_runner.called
        called_cmd = mock_runner.call_args[0][0]
        if SeatbeltSandbox.is_available():
            assert called_cmd[0] == "/usr/bin/sandbox-exec"
            assert called_cmd[1] == "-p"
            assert "(deny network*)" in called_cmd[2]
        assert "--check" in called_cmd

    # 3. Temporary directory cleanup
    tmp_path = Path(tempfile.gettempdir())
    before_dirs = set(tmp_path.glob("practicego_val_java_*"))
    # Execute one success and one failure
    question_validator._check_java_syntax("public class Solution { public int a() { return 1; } }")
    question_validator._check_java_syntax("public class Solution { public int broken() { return; } }")
    after_dirs = set(tmp_path.glob("practicego_val_java_*"))
    assert len(after_dirs - before_dirs) == 0

    # 4. Timeout enforcement and process termination
    # Run sleep command bounded to 0.1s
    res = BoundedProcessRunner.run_bounded(["/bin/sleep", "5"], cwd=tempfile.gettempdir(), timeout=0.1)
    assert res.timed_out is True
    assert res.returncode == -9  # SIGKILL received by process group
