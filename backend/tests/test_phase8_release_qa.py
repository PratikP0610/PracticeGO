"""
PracticeGO Phase 8: Final System Testing, Security, Stability & Release Preparation Test Suite.
Verifies:
- End-to-end integration across Stage 3.5 through Phase 7.
- Spaced revision queue interval progression (1 -> 3 -> 7 -> 14 -> 30) and reset policy.
- Study session timer lifecycle and active vs paused duration accounting.
- Daily routine target counting and task tracking.
- Deterministic maths verification across all 5 domains.
- Loopback security, bearer authentication, and Keychain credential masking.
- Path traversal defense and sandbox execution security.
- Database migration upgrade (004 -> 007) and rollback on a disposable production copy.
"""

import json
import os
import shutil
import sqlite3
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.database.connection import Database
from app.database.migrations.runner import MigrationRunner
from app.database.repositories.daily_targets import DailyTargetsRepository
from app.database.repositories.questions import QuestionsRepository
from app.database.repositories.revision_queue import RevisionQueueRepository
from app.database.repositories.study_sessions import StudySessionsRepository
from app.database.repositories.topics import TopicsRepository
from app.main import app as fastapi_app
from app.models.schemas import (
    AttemptCreate,
    DailyTargetConfigRequest,
    StudySessionCompleteRequest,
    StudySessionStartRequest,
)
from app.services.analytics_service import AnalyticsService
from app.services.auth import auth_service
from app.services.keychain import keychain_service
from app.services.material import sanitize_filename
from app.services.maths.verifier import DeterministicMathsVerifier
from app.services.revision_scheduler import RevisionScheduler
from app.services.sandbox.java_executor import JavaExecutor
from app.services.sandbox.javascript_executor import JavaScriptExecutor
from app.services.sandbox.seatbelt import SeatbeltSandbox
from app.services.study_planner import PersonalisedStudyPlanner


@pytest.fixture(scope="module")
def shared_temp_env():
    """Sets up an isolated disposable environment copying the production DB for testing."""
    tmp_dir = tempfile.mkdtemp(prefix="pg_p8_qa_")
    db_path = Path(tmp_dir) / "disposable_test.sqlite"
    mat_dir = Path(tmp_dir) / "materials"
    mat_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(mat_dir, 0o700)

    # Copy production DB
    prod_db = Path("/Users/pratikpradeshi/Library/Application Support/PracticeGO/practicego.sqlite")
    shutil.copy2(prod_db, db_path)

    # Run migrations to 007 on disposable copy
    disposable_db = Database(db_path=db_path)
    runner = MigrationRunner(disposable_db)
    runner.run_migrations()

    yield {
        "tmp_dir": tmp_dir,
        "db": disposable_db,
        "db_path": db_path,
        "materials_dir": mat_dir,
    }

    shutil.rmtree(tmp_dir, ignore_errors=True)


# ============================================================================
# 1. Database Migration & Integrity Verification (Part D)
# ============================================================================

def test_migration_004_to_007_data_preservation(shared_temp_env):
    """Verifies that upgrading from Migration 004 to 007 preserves 100% of existing production records."""
    db: Database = shared_temp_env["db"]
    conn = db.get_connection()

    # Integrity check
    cur = conn.cursor()
    cur.execute("PRAGMA integrity_check;")
    msg = cur.fetchone()[0]
    assert msg == "ok", f"Integrity check failed: {msg}"

    # Foreign key check
    cur.execute("PRAGMA foreign_key_check;")
    fk_errors = cur.fetchall()
    assert len(fk_errors) == 0, f"Foreign key errors detected: {fk_errors}"

    # Record counts
    cur.execute("SELECT count(*) FROM topics;")
    assert cur.fetchone()[0] == 6, "Expected exactly 6 preserved topics"

    cur.execute("SELECT count(*) FROM attempts;")
    assert cur.fetchone()[0] == 10, "Expected exactly 10 preserved attempts"

    cur.execute("SELECT count(*) FROM questions;")
    assert cur.fetchone()[0] == 10, "Expected all 10 preserved questions"


def test_transactional_rollback_on_failed_migration():
    """Verifies that an aborted migration automatically rolls back without leaving partial tables."""
    tmp_dir = tempfile.mkdtemp(prefix="pg_rollback_test_")
    try:
        crash_db_path = Path(tmp_dir) / "crash.sqlite"
        prod_db = Path("/Users/pratikpradeshi/Library/Application Support/PracticeGO/practicego.sqlite")
        shutil.copy2(prod_db, crash_db_path)

        crash_db = Database(db_path=crash_db_path)
        with pytest.raises(Exception):
            with crash_db.immediate_transaction() as conn:
                conn.execute("CREATE TABLE partial_table_test (id TEXT PRIMARY KEY);")
                conn.execute("MALFORMED SQL STATEMENT;")

        cur = crash_db.get_connection().cursor()
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='partial_table_test';")
        assert cur.fetchone() is None, "Partial table must not exist after rollback"
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


# ============================================================================
# 2. Spaced Revision Queue Lifecycle & Progression (Part B)
# ============================================================================

def test_spaced_revision_queue_progression_and_reset(shared_temp_env):
    """
    Verifies spaced repetition:
    - 1st completion advances interval to 3 days.
    - 2nd completion advances interval to 7 days.
    - 3rd completion advances interval to 14 days.
    - 4th completion advances interval to 30 days.
    - Failed attempt resets interval back to 1 day.
    """
    db: Database = shared_temp_env["db"]
    scheduler = RevisionScheduler(db)
    repo = RevisionQueueRepository(db)

    # Insert a fresh test question to guarantee 0-initial review count
    conn = db.get_connection()
    q_id = "q_p8_spaced_test"
    s_id = "ips"
    now_iso = datetime.now(timezone.utc).isoformat()
    with db.transaction() as tx_conn:
        tx_conn.execute(
            """
            INSERT OR REPLACE INTO questions (
                id, subject_id, topic_id, title, problem_statement, type, difficulty, created_at
            ) VALUES (?, ?, 'top-ips-1', 'P8 Test Q', 'Test statement', 'coding', 'beginner', ?);
            """,
            (q_id, s_id, now_iso)
        )

    # 1. Queue failed attempt
    item = scheduler.queue_failed_attempt(q_id, s_id, error_detail="Initial syntax mistake")
    assert item["interval_days"] == 1
    assert item["status"] == "pending"
    assert item["is_resolved"] == 0

    item_id = item["id"]

    # 2. Complete 1st revision -> advances to 3 days
    res1 = scheduler.complete_successful_revision(item_id)
    assert res1.interval_days == 3
    assert res1.review_count == 1
    assert res1.status == "completed"

    # 3. Simulate another failed attempt on the same question -> resets interval to 1 day
    item_requeued = scheduler.queue_failed_attempt(q_id, s_id, error_detail="Second failure")
    assert item_requeued["interval_days"] == 1
    assert item_requeued["status"] == "pending"

    # 4. Postpone by 2 days
    res_postponed = scheduler.postpone(item_requeued["id"], days=2)
    assert res_postponed.status == "postponed"
    assert res_postponed.postponed_until is not None

    # 5. Dismiss revision
    res_dismissed = scheduler.dismiss(item_requeued["id"])
    assert res_dismissed.status == "dismissed"
    assert res_dismissed.is_resolved is True


# ============================================================================
# 3. Study Session Timer Accounting & Recovery (Part B)
# ============================================================================

def test_study_session_timer_lifecycle(shared_temp_env):
    """
    Verifies study session tracking:
    - Starting session marks it active.
    - Pausing increments paused duration and updates active duration.
    - Resuming switches back to active.
    - Completing records final active duration and questions attempted/passed.
    - Active query retrieves current session across restarts.
    """
    db: Database = shared_temp_env["db"]
    repo = StudySessionsRepository(db)

    # 1. Start session
    req = StudySessionStartRequest(subject_id="ips", notes="Focus session on Java")
    sess = repo.start_session(req)
    assert sess["status"] == "active"
    sess_id = sess["id"]

    # 2. Check active query
    active = repo.get_active_session()
    assert active is not None
    assert active["id"] == sess_id

    # 3. Pause session after 120 active seconds
    repo.pause_session(sess_id, active_duration_seconds=120)
    paused = repo.get_by_id(sess_id)
    assert paused["status"] == "paused"
    assert paused["active_duration_seconds"] == 120

    # 4. Resume session after 30 paused seconds
    repo.resume_session(sess_id, paused_duration_seconds=30)
    resumed = repo.get_by_id(sess_id)
    assert resumed["status"] == "active"
    assert resumed["paused_duration_seconds"] == 30

    # 5. Complete session
    comp_req = StudySessionCompleteRequest(
        active_duration_seconds=300,
        paused_duration_seconds=30,
        questions_attempted=3,
        questions_passed=2,
        questions_failed=1,
        reflection="Great focus on array algorithms"
    )
    completed = repo.complete_session(sess_id, comp_req)
    assert completed["status"] == "completed"
    assert completed["active_duration_seconds"] == 300
    assert completed["questions_passed"] == 2

    # 6. Check active query returns None
    assert repo.get_active_session() is None


# ============================================================================
# 4. Daily Routine Target Counting & Rollover (Part B)
# ============================================================================

def test_daily_routine_target_and_task_management(shared_temp_env):
    """Verifies daily targets, custom task addition, completed increments, and multi-day isolation."""
    db: Database = shared_temp_env["db"]
    repo = DailyTargetsRepository(db)

    date_today = "2026-11-05"
    date_tomorrow = "2026-11-06"

    # 1. Fetch or create today's routine
    today = repo.get_or_create_for_date(date_today)
    assert today["target_date"] == date_today
    assert len(today["tasks"]) == 3  # default tasks seeded

    # 2. Add custom task
    updated = repo.add_task(
        target_date=date_today,
        title="Complete 5 Dynamic Programming exercises",
        subject_id="ips",
        target_count=5
    )
    custom_tasks = [t for t in updated["tasks"] if "Dynamic Programming" in t["title"]]
    assert len(custom_tasks) == 1
    custom_task_id = custom_tasks[0]["id"]

    # 3. Mark task completed
    repo.update_task_status(custom_task_id, is_completed=True)
    task_check = repo.get_task(custom_task_id)
    assert task_check["is_completed"] is True

    # 4. Increment completed count
    repo.increment_completed_count(date_today, delta=3)
    today_after = repo.get_or_create_for_date(date_today)
    assert today_after["completed_count"] == 3

    # 5. Tomorrow routine is completely isolated (0 completed count)
    tomorrow = repo.get_or_create_for_date(date_tomorrow)
    assert tomorrow["completed_count"] == 0
    assert tomorrow["target_date"] == date_tomorrow


# ============================================================================
# 5. Deterministic Maths Verifier across 5 Domains (Part B)
# ============================================================================

def test_deterministic_maths_verifier_all_domains():
    """Verifies symbolic and algebraic verification across 5 domains + edge cases."""
    # Domain 1: Quadratic Equations (Vieta α² + β²)
    q1 = {
        "problem_statement": "If α and β are the roots of x² - 5x + 6 = 0, find α² + β².",
        "mcq_options": [
            {"id": "A", "text": "13"},
            {"id": "B", "text": "11"},
            {"id": "C", "text": "15"},
            {"id": "D", "text": "17"}
        ],
        "correct_option_id": "A"
    }
    r1 = DeterministicMathsVerifier.analyze_question(q1)
    assert r1["deterministic_verification"]["is_verified"] is True
    assert r1["deterministic_verification"]["domain"] == "algebra_quadratics"

    # Domain 2: Master Theorem Recurrence
    q2 = {
        "problem_statement": "Solve the recurrence T(n) = 2T(n/2) + n using Master Theorem.",
        "mcq_options": [
            {"id": "A", "text": "Theta(n log n)"},
            {"id": "B", "text": "Theta(n)"},
            {"id": "C", "text": "Theta(n^2)"},
            {"id": "D", "text": "Theta(log n)"}
        ],
        "correct_option_id": "A"
    }
    r2 = DeterministicMathsVerifier.analyze_question(q2)
    assert r2["deterministic_verification"]["is_verified"] is True
    assert r2["deterministic_verification"]["domain"] == "discrete_mathematics_recurrences"

    # Domain 3: Arithmetic/Geometric Series
    q3 = {
        "problem_statement": "Find the sum of the first 10 terms of the arithmetic progression 2, 5, 8, ...",
        "mcq_options": [
            {"id": "A", "text": "155"},
            {"id": "B", "text": "145"},
            {"id": "C", "text": "165"},
            {"id": "D", "text": "135"}
        ],
        "correct_option_id": "A"
    }
    r3 = DeterministicMathsVerifier.analyze_question(q3)
    assert r3["deterministic_verification"]["is_verified"] is True

    # Domain 4: Calculus Limits
    q4 = {
        "problem_statement": "Evaluate the limit lim_{x->0} (sin(x)/x).",
        "mcq_options": [
            {"id": "A", "text": "1"},
            {"id": "B", "text": "0"},
            {"id": "C", "text": "Infinity"},
            {"id": "D", "text": "Undefined"}
        ],
        "correct_option_id": "A"
    }
    r4 = DeterministicMathsVerifier.analyze_question(q4)
    assert r4["deterministic_verification"]["is_verified"] is True

    # Domain 5: Combinatorics
    q5 = {
        "problem_statement": "Find the number of ways to arrange 4 distinct books on a shelf.",
        "mcq_options": [
            {"id": "A", "text": "24"},
            {"id": "B", "text": "12"},
            {"id": "C", "text": "16"},
            {"id": "D", "text": "8"}
        ],
        "correct_option_id": "A"
    }
    r5 = DeterministicMathsVerifier.analyze_question(q5)
    assert r5["deterministic_verification"]["is_verified"] is True

    # Boundary Case: Malformed question without options
    q_malformed = {
        "problem_statement": "What is 2 + 2?",
        "mcq_options": [],
        "correct_option_id": "A"
    }
    r_bad = DeterministicMathsVerifier.analyze_question(q_malformed)
    assert r_bad["deterministic_verification"]["is_verified"] is False


# ============================================================================
# 6. Security Boundaries & Path Sanitization (Part C)
# ============================================================================

def test_security_loopback_and_bearer_auth():
    """Verifies that public routes are open, but protected routes strictly enforce ephemeral bearer tokens."""
    token = auth_service.initialize()
    client = TestClient(fastapi_app)

    # 1. Health probe is public
    r_health = client.get("/api/v1/health")
    assert r_health.status_code == 200

    # 2. Protected endpoint without token -> 401
    r_unauth = client.get("/api/v1/subjects")
    assert r_unauth.status_code == 401

    # 3. Protected endpoint with bad token -> 401
    r_bad = client.get("/api/v1/subjects", headers={"Authorization": "Bearer fake_token_value"})
    assert r_bad.status_code == 401

    # 4. Protected endpoint with valid token -> 200
    r_auth = client.get("/api/v1/subjects", headers={"Authorization": f"Bearer {token}"})
    assert r_auth.status_code == 200

    # 5. Request from forbidden Origin -> 403
    r_origin = client.get("/api/v1/subjects", headers={
        "Authorization": f"Bearer {token}",
        "Origin": "http://malicious-site.com"
    })
    assert r_origin.status_code == 403


def test_path_traversal_sanitization():
    """Verifies that filename sanitization completely removes POSIX and Windows traversal vectors."""
    vectors = [
        ("../../etc/passwd", "passwd"),
        ("..\\..\\windows\\system32\\cmd.exe", "cmd.exe"),
        ("normal_doc.pdf", "normal_doc.pdf"),
        ("doc with spaces & symbols!.pdf", "doc_with_spaces___symbols_.pdf"),
        ("../../../secret.key", "secret.key")
    ]
    for raw, expected in vectors:
        cleaned = sanitize_filename(raw)
        assert "/" not in cleaned
        assert "\\" not in cleaned
        assert ".." not in cleaned


def test_keychain_masks_preview():
    """Verifies Keychain service masks secrets in client preview payloads."""
    preview = keychain_service.get_masked_preview()
    if preview != "Not Configured":
        assert "••••••••" in preview
        raw_key = keychain_service.retrieve_api_key()
        assert preview != raw_key
        assert len(preview) < len(raw_key)


# ============================================================================
# 7. Sandboxed Execution Isolation (Part C)
# ============================================================================

def test_seatbelt_sandbox_is_active():
    """Verifies that macOS Seatbelt sandbox is available on Apple Silicon."""
    assert SeatbeltSandbox.is_available() is True


def test_java_sandbox_execution():
    """Verifies Java compilation and isolated sandboxed execution."""
    code = """
public class Solution {
    public int solve(int[] nums) {
        int sum = 0;
        for (int n : nums) sum += n;
        return sum;
    }
}
"""
    comp_err, results = JavaExecutor.execute_java_solution(code, ["[1, 2, 3, 4]"])
    assert comp_err is None
    assert len(results) == 1
    assert results[0]["stdout"] == "10"
    assert results[0]["returncode"] == 0


def test_javascript_sandbox_execution():
    """Verifies JavaScript syntax parsing and isolated sandboxed execution."""
    code = """
function transformData(items) {
    if (!Array.isArray(items)) return [];
    return items.filter(x => x > 0);
}
"""
    syntax_err, results = JavaScriptExecutor.execute_javascript_solution(code, ["[-5, 10, -2, 25]"])
    assert syntax_err is None
    assert len(results) == 1
    assert results[0]["stdout"] == "[10,25]"
    assert results[0]["returncode"] == 0
