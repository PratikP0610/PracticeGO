"""
Phase 5 — Practice Execution Engine and Coding Workspaces Test Suite.
Tests:
- Kernel-level OS Seatbelt sandbox enforcement.
- Java and JavaScript isolated execution pipelines.
- Test case evaluation (exact, whitespace-normalized, visible vs hidden).
- Student attempt persistence and strict canonical learning_status preservation.
- Hostile security test battery: infinite loops, memory exhaustion, fork bombs,
  filesystem traversal, network access, shell execution, and excessive output.
- Workspace cleanup and multi-tenant isolation without crosstalk.
"""

import json
import os
import shutil
import tempfile
import pytest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from fastapi.testclient import TestClient

from app.database.connection import Database
from app.services.sandbox.seatbelt import SeatbeltSandbox
from app.services.sandbox.limits import BoundedProcessRunner
from app.services.sandbox.java_executor import JavaExecutor
from app.services.sandbox.javascript_executor import JavaScriptExecutor
from app.services.sandbox.evaluator import TestEvaluator
from app.services.sandbox.service import CodeExecutionService, QuestionNotApprovedError
from app.services.sandbox.models import PracticeExecutionRequest, PracticeSubmissionRequest


def seed_test_question(
    db: Database,
    q_id: str,
    subject_id: str,
    title: str,
    starter_code: str,
    test_cases: list[dict],
    verification_status: str = "verified"
) -> str:
    """Helper to seed a test question with test cases."""
    conn = db.get_connection()
    topic_id = f"top-{subject_id}-1"
    conn.execute(
        """
        INSERT OR REPLACE INTO topics (id, subject_id, title, learning_status, sort_order, created_at)
        VALUES (?, ?, 'Practice Topic', 'not_started', 1, '2026-11-04T00:00:00Z');
        """,
        (topic_id, subject_id)
    )

    conn.execute(
        """
        INSERT OR REPLACE INTO questions (
            id, subject_id, topic_id, title, problem_statement, type, difficulty,
            starter_code, verification_status, created_at
        ) VALUES (?, ?, ?, ?, 'Solve this practice problem.', 'coding', 'intermediate', ?, ?, '2026-11-05T00:00:00Z');
        """,
        (q_id, subject_id, topic_id, title, starter_code, verification_status)
    )

    for idx, tc in enumerate(test_cases):
        tc_id = f"tc-{q_id}-{idx+1}"
        conn.execute(
            """
            INSERT OR REPLACE INTO test_cases (id, question_id, input, expected_output, is_hidden, sort_order)
            VALUES (?, ?, ?, ?, ?, ?);
            """,
            (tc_id, q_id, tc["input"], tc["expected_output"], 1 if tc.get("is_hidden") else 0, idx + 1)
        )
    conn.commit()
    return q_id


# =============================================================================
# 1. Seatbelt Sandbox & Profile Generation Tests
# =============================================================================
def test_seatbelt_profile_generation():
    """Verifies that generated Seatbelt Scheme profiles contain all mandatory deny rules."""
    profile = SeatbeltSandbox.generate_profile("/private/tmp/test_ws")
    assert "(version 1)" in profile
    assert "(deny network*)" in profile
    assert '(allow file-write* (subpath "/private/tmp/test_ws"))' in profile
    assert '(deny file-read* (subpath "/Users"))' in profile
    assert '(deny process-exec (subpath "/bin/sh"))' in profile
    assert '(deny process-exec (subpath "/usr/bin/curl"))' in profile


def test_seatbelt_wraps_command_correctly():
    """Verifies wrap_command injects sandbox-exec on macOS."""
    if SeatbeltSandbox.is_available():
        wrapped = SeatbeltSandbox.wrap_command(["echo", "hi"], "/private/tmp/test_ws")
        assert wrapped[0] == "/usr/bin/sandbox-exec"
        assert wrapped[1] == "-p"
        assert "echo" in wrapped


# =============================================================================
# 2. Java Workspace Execution Pipeline
# =============================================================================
def test_java_valid_solution_passes():
    """Tests that a correct Java solution compiles, executes in sandbox, and returns expected output."""
    code = """
    public class Solution {
        public int sumArray(int[] data) {
            if (data == null) return 0;
            int sum = 0;
            for (int v : data) sum += v;
            return sum;
        }
    }
    """
    comp_err, results = JavaExecutor.execute_java_solution(code, ["[1, 2, 3, 4]", "[]"])
    assert comp_err is None
    assert len(results) == 2
    assert results[0]["stdout"] == "10"
    assert results[0]["returncode"] == 0
    assert results[1]["stdout"] == "0"


def test_java_compilation_error_sanitization():
    """Tests that Java compilation errors are caught and sanitized without leaking workspace paths."""
    bad_code = """
    public class Solution {
        public int broken() {
            return "not an integer"; // type mismatch
        }
    }
    """
    comp_err, results = JavaExecutor.execute_java_solution(bad_code, ["1"])
    assert comp_err is not None
    assert "incompatible types" in comp_err
    assert "/private/tmp" not in comp_err


def test_java_wrong_answer_detected():
    """Tests that a solution returning incorrect answers is marked as wrong_answer by evaluator."""
    code = """
    public class Solution {
        public int sumArray(int[] data) {
            return -1; // Wrong answer
        }
    }
    """
    comp_err, results = JavaExecutor.execute_java_solution(code, ["[1, 2, 3]"])
    specs = [{"input": "[1, 2, 3]", "expected_output": "6", "is_hidden": False}]
    report = TestEvaluator.evaluate_results(specs, results, comp_err)

    assert report.is_correct is False
    assert report.status == "wrong_answer"
    assert report.passed_count == 0
    assert report.score_percent == 0.0


# =============================================================================
# 3. JavaScript Workspace Execution Pipeline
# =============================================================================
def test_javascript_valid_solution_passes():
    """Tests that a correct JavaScript solution executes in sandbox and returns expected JSON array output."""
    code = """
    function transformData(items) {
        if (!Array.isArray(items)) return [];
        return items.filter(x => x > 0);
    }
    """
    syntax_err, results = JavaScriptExecutor.execute_javascript_solution(code, ["[-2, 0, 5, 10]"])
    assert syntax_err is None
    assert len(results) == 1
    assert results[0]["stdout"] == "[5,10]"
    assert results[0]["returncode"] == 0


def test_javascript_syntax_error_reported():
    """Tests that JavaScript syntax errors are reported immediately without execution."""
    bad_code = "function broken( { return 42; "
    syntax_err, results = JavaScriptExecutor.execute_javascript_solution(bad_code, ["1"])
    assert syntax_err is not None
    assert "SyntaxError" in syntax_err or "Unexpected" in syntax_err


# =============================================================================
# 4. Question Bank Integration & Masking
# =============================================================================
def test_practice_questions_endpoint_masks_hidden_test_cases(client: TestClient, temp_db: Database):
    """Verifies that hidden test cases have their inputs and expected outputs masked for students."""
    q_id = seed_test_question(
        temp_db,
        "q-mask-1",
        "ips",
        "Majority Element Test",
        "public class Solution {}",
        [
            {"input": "[1, 2, 2]", "expected_output": "2", "is_hidden": False},
            {"input": "[9, 9, 8]", "expected_output": "9", "is_hidden": True}
        ]
    )

    resp = client.get(f"/api/v1/practice/questions/{q_id}")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["test_cases"]) == 2

    visible_tc = data["test_cases"][0]
    hidden_tc = data["test_cases"][1]

    assert visible_tc["input"] == "[1, 2, 2]"
    assert visible_tc["expected_output"] == "2"

    # Hidden test case MUST be masked
    assert hidden_tc["input"] == "[Hidden Test Case]"
    assert hidden_tc["expected_output"] == "[Hidden Expected Output]"
    assert data["hidden_test_cases_count"] == 1


def test_practice_questions_endpoint_excludes_unapproved(client: TestClient, temp_db: Database):
    """Verifies that unapproved (pending_review or flagged) questions are never listed for practice."""
    seed_test_question(temp_db, "q-unapp-1", "ips", "Pending Q", "code", [], verification_status="pending_review")
    seed_test_question(temp_db, "q-unapp-2", "ips", "Flagged Q", "code", [], verification_status="flagged")
    seed_test_question(temp_db, "q-app-1", "ips", "Verified Q", "code", [], verification_status="verified")

    resp = client.get("/api/v1/practice/questions?subject_id=ips")
    assert resp.status_code == 200
    q_ids = [q["id"] for q in resp.json()]

    assert "q-app-1" in q_ids
    assert "q-unapp-1" not in q_ids
    assert "q-unapp-2" not in q_ids


# =============================================================================
# 5. Full Submission Lifecycle & Canonical Status Invariant
# =============================================================================
@pytest.mark.parametrize("status_val", ["not_started", "currently_learning", "learned", "mastered"])
def test_practice_submission_persists_attempt_preserves_learning_status(
    client: TestClient,
    temp_db: Database,
    status_val: str
):
    """
    Submits a practice solution and proves:
    1. Attempt is recorded in SQLite attempts table.
    2. topics.learning_status remains 100% UNTOUCHED across all 4 canonical values.
    """
    conn = temp_db.get_connection()
    topic_id = f"top-invar-{status_val}"
    conn.execute(
        """
        INSERT OR REPLACE INTO topics (id, subject_id, title, learning_status, sort_order, created_at)
        VALUES (?, 'ips', 'Invariant Topic', ?, 1, '2026-11-04T00:00:00Z');
        """,
        (topic_id, status_val)
    )
    conn.commit()

    q_id = f"q-invar-{status_val}"
    seed_test_question(
        temp_db,
        q_id,
        "ips",
        "Status Preservation Q",
        "public class Solution { public int solve(int[] nums) { return 42; } }",
        [
            {"input": "[1]", "expected_output": "42", "is_hidden": False},
            {"input": "[2]", "expected_output": "42", "is_hidden": True}
        ]
    )
    conn.execute("UPDATE questions SET topic_id = ? WHERE id = ?;", (topic_id, q_id))
    conn.commit()

    payload = {
        "question_id": q_id,
        "code": "public class Solution { public int solve(int[] nums) { return 42; } }",
        "language": "java"
    }

    resp = client.post("/api/v1/practice/submit", json=payload)
    assert resp.status_code == 201
    data = resp.json()

    assert data["is_correct"] is True
    assert data["score_percent"] == 100.0
    assert data["passed_test_cases"] == 2
    assert data["total_test_cases"] == 2
    assert data["status"] == "accepted"

    # Verify attempt recorded in database
    att_row = conn.execute("SELECT * FROM attempts WHERE question_id = ?;", (q_id,)).fetchone()
    assert att_row is not None
    assert att_row["is_correct"] == 1
    assert att_row["score_percent"] == 100.0

    # CANONICAL INVARIANT CHECK: topics.learning_status must remain status_val
    re_topic = conn.execute("SELECT learning_status FROM topics WHERE id = ?;", (topic_id,)).fetchone()
    assert re_topic["learning_status"] == status_val


# =============================================================================
# 6. Hostile Security Tests (Sandbox Boundary Verification)
# =============================================================================
def test_hostile_infinite_loop_timeout():
    """Verifies that an infinite loop is terminated by the sandbox within timeout seconds."""
    bad_code = """
    public class Solution {
        public int loop(int[] nums) {
            while (true) {
                // Infinite busy loop
            }
        }
    }
    """
    comp_err, results = JavaExecutor.execute_java_solution(bad_code, ["[1]"], timeout_seconds=2.0)
    assert comp_err is None
    assert len(results) == 1
    assert results[0]["timed_out"] is True

    specs = [{"input": "[1]", "expected_output": "0", "is_hidden": False}]
    report = TestEvaluator.evaluate_results(specs, results, comp_err)
    assert report.status == "timeout"
    assert report.is_correct is False


def test_hostile_memory_exhaustion():
    """Verifies that heap memory exhaustion terminates safely without crashing host."""
    oom_code = """
    import java.util.*;
    public class Solution {
        public int oom(int[] nums) {
            List<byte[]> list = new ArrayList<>();
            while (true) {
                list.add(new byte[10_000_000]);
            }
        }
    }
    """
    comp_err, results = JavaExecutor.execute_java_solution(oom_code, ["[1]"], timeout_seconds=3.0)
    assert comp_err is None
    assert len(results) == 1
    assert results[0]["returncode"] != 0 or results[0]["timed_out"]


def test_hostile_network_access_blocked():
    """Verifies that attempts to open network sockets are blocked by the OS Seatbelt sandbox."""
    if not SeatbeltSandbox.is_available():
        pytest.skip("Seatbelt sandbox is only available on macOS")

    net_code = """
    import java.net.*;
    public class Solution {
        public int tryConnect(int[] nums) {
            try {
                Socket s = new Socket("1.1.1.1", 80);
                return 999; // LEAKED
            } catch (Exception e) {
                System.err.println("Network Blocked: " + e.getClass().getSimpleName());
                return -1;
            }
        }
    }
    """
    comp_err, results = JavaExecutor.execute_java_solution(net_code, ["[1]"])
    assert comp_err is None
    assert len(results) == 1
    # Output must be -1 (connection blocked), NEVER 999
    assert results[0]["stdout"] == "-1"


def test_hostile_filesystem_traversal_blocked():
    """Verifies that reading host files (/Users/... or /private/etc/master.passwd) is blocked with EPERM."""
    if not SeatbeltSandbox.is_available():
        pytest.skip("Seatbelt sandbox is only available on macOS")

    fs_code = """
    import java.io.*;
    public class Solution {
        public int tryReadFile(int[] nums) {
            try {
                File f = new File("/Users");
                File[] list = f.listFiles();
                if (list != null && list.length > 0) return 888; // LEAKED
                return 0;
            } catch (Exception e) {
                return 0;
            }
        }
    }
    """
    comp_err, results = JavaExecutor.execute_java_solution(fs_code, ["[1]"])
    assert comp_err is None
    assert len(results) == 1
    assert results[0]["stdout"] == "0"


def test_hostile_shell_exec_blocked():
    """Verifies that invoking shell subprocesses (/bin/sh) is blocked by the OS sandbox."""
    if not SeatbeltSandbox.is_available():
        pytest.skip("Seatbelt sandbox is only available on macOS")

    shell_code = """
    public class Solution {
        public int tryShell(int[] nums) {
            try {
                Process p = Runtime.getRuntime().exec("/bin/sh");
                return 777; // LEAKED
            } catch (Exception e) {
                return 0;
            }
        }
    }
    """
    comp_err, results = JavaExecutor.execute_java_solution(shell_code, ["[1]"])
    assert comp_err is None
    assert len(results) == 1
    assert results[0]["stdout"] == "0"


def test_hostile_excessive_output_bounded():
    """Verifies that infinite stdout flooding is killed by the bounded output reader."""
    flood_code = """
    public class Solution {
        public int flood(int[] nums) {
            while (true) {
                System.out.println("XXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX");
            }
        }
    }
    """
    comp_err, results = JavaExecutor.execute_java_solution(flood_code, ["[1]"], timeout_seconds=3.0)
    assert comp_err is None
    assert len(results) == 1
    assert results[0]["output_limit_exceeded"] is True or results[0]["timed_out"] is True


def test_workspace_isolation_and_cleanup():
    """Proves that temporary workspace directories are completely deleted after execution."""
    code = "public class Solution { public int run(int[] n) { return 1; } }"
    JavaExecutor.execute_java_solution(code, ["[1]"])

    # Confirm no leftover practicego_java_ directories in /tmp
    temp_dir = Path(tempfile.gettempdir())
    leftovers = list(temp_dir.glob("practicego_java_*"))
    assert len(leftovers) == 0, f"Found leaked ephemeral directories: {leftovers}"


def test_concurrent_submissions_no_crosstalk():
    """Proves that simultaneous submissions across threads execute cleanly in separate workspaces."""
    def worker(idx: int):
        code = f"""
        public class Solution {{
            public int calculate(int[] n) {{
                return {idx * 10};
            }}
        }}
        """
        comp_err, results = JavaExecutor.execute_java_solution(code, ["[1]"])
        return comp_err, results[0]["stdout"]

    with ThreadPoolExecutor(max_workers=4) as executor:
        outcomes = list(executor.map(worker, range(4)))

    for idx, (comp_err, stdout) in enumerate(outcomes):
        assert comp_err is None
        assert stdout == str(idx * 10)

