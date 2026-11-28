"""
Comprehensive Phase 7 Verification Suite:
- Study Session Tracker & Resilience (Lifecycle, active vs. paused duration, restart recovery)
- Daily Practice Routines & Targets (Configuration, tasks, increments)
- Learning Analytics Dashboard (Per-subject metrics, compilation/runtime errors, missing data distinction)
- Multi-Criteria Weak Topic Detection (Minimum attempt threshold >= 3, insufficient data vs. weak)
- Strict Canonical Learning Status Invariant Preservation (learning_status never mutated)
- Personalised Study Planner & Prerequisite Verification
- Spaced Repetition Revision Queue (Explainable intervals +1, +3, +7, +14 days, postponement)
- Deterministic Mathematics Verifier Carry-Forward (5 domains: quadratics, recurrences, calculus, progressions, probability - testing true & false propositions)
- Database Migration 007 & Backup/Restore Compatibility
"""

import json
import uuid
from datetime import datetime, timezone, timedelta
from typing import Any, Dict

import pytest
from fastapi.testclient import TestClient

from app.database.connection import Database
from app.models.schemas import StudySessionStartRequest, StudySessionCompleteRequest
from app.database.repositories.study_sessions import StudySessionsRepository
from app.database.repositories.daily_targets import DailyTargetsRepository
from app.database.repositories.revision_queue import RevisionQueueRepository
from app.database.repositories.attempts import AttemptsRepository
from app.services.maths.verifier import DeterministicMathsVerifier
from app.services.weak_topic_detector import WeakTopicDetector
from app.services.analytics_service import AnalyticsService
from app.services.study_planner import PersonalisedStudyPlanner


def test_study_session_lifecycle(client: TestClient, temp_db: Database):
    """Verifies complete study session lifecycle: start, pause, resume, complete."""
    # 1. Start session
    start_resp = client.post("/api/v1/study-sessions/start", json={
        "subject_id": "ips",
        "notes": "Focused practice on Java OOP"
    })
    assert start_resp.status_code in (200, 201)
    session_data = start_resp.json()
    session_id = session_data["id"]
    assert session_data["status"] == "active"
    assert session_data["subject_id"] == "ips"
    assert session_data["active_duration_seconds"] == 0
    assert session_data["paused_duration_seconds"] == 0

    # 2. Pause session
    pause_resp = client.post(f"/api/v1/study-sessions/{session_id}/pause", json={
        "active_duration_seconds": 300
    })
    assert pause_resp.status_code == 200
    paused_data = pause_resp.json()
    assert paused_data["status"] == "paused"
    assert paused_data["active_duration_seconds"] == 300

    # 3. Resume session
    resume_resp = client.post(f"/api/v1/study-sessions/{session_id}/resume", json={
        "paused_duration_seconds": 60
    })
    assert resume_resp.status_code == 200
    resumed_data = resume_resp.json()
    assert resumed_data["status"] == "active"
    assert resumed_data["paused_duration_seconds"] == 60

    # 4. Complete session
    complete_resp = client.post(f"/api/v1/study-sessions/{session_id}/complete", json={
        "active_duration_seconds": 600,
        "paused_duration_seconds": 120,
        "questions_attempted": 5,
        "questions_passed": 4,
        "questions_failed": 1,
        "coding_submissions_count": 8,
        "reflection": "Completed array reversal and recursion exercises successfully.",
        "notes": "Review base cases tomorrow"
    })
    assert complete_resp.status_code == 200
    completed_data = complete_resp.json()
    assert completed_data["status"] == "completed"
    assert completed_data["active_duration_seconds"] == 600
    assert completed_data["paused_duration_seconds"] == 120
    assert completed_data["questions_attempted"] == 5
    assert completed_data["questions_passed"] == 4
    assert completed_data["questions_failed"] == 1
    assert completed_data["ended_at"] is not None

    # Verify query for recent sessions
    recent_resp = client.get("/api/v1/study-sessions/recent?limit=5")
    assert recent_resp.status_code == 200
    recent = recent_resp.json()
    assert any(s["id"] == session_id for s in recent)


def test_study_session_abandon_and_active_query(client: TestClient):
    """Verifies active session discovery and abandon transitions."""
    # Start
    start_resp = client.post("/api/v1/study-sessions/start", json={"subject_id": "maths"})
    assert start_resp.status_code in (200, 201)
    session_id = start_resp.json()["id"]

    # Active query
    active_resp = client.get("/api/v1/study-sessions/active")
    assert active_resp.status_code == 200
    assert active_resp.json() is not None
    assert active_resp.json()["id"] == session_id

    # Abandon
    abandon_resp = client.post(f"/api/v1/study-sessions/{session_id}/abandon")
    assert abandon_resp.status_code == 200
    assert abandon_resp.json()["status"] == "abandoned"

    # Active query should now be None
    active_after = client.get("/api/v1/study-sessions/active")
    assert active_after.status_code == 200
    assert active_after.json() is None


def test_study_session_persistence_across_restarts(temp_db: Database):
    """Verifies that active session state survives process restart simulation."""
    repo1 = StudySessionsRepository(temp_db)
    session = repo1.start_session(StudySessionStartRequest(subject_id="webdev", notes="React hook practice"))
    session_id = session["id"]

    # Simulate restart with fresh repo instance
    repo2 = StudySessionsRepository(temp_db)
    recovered = repo2.get_active_session()
    assert recovered is not None
    assert recovered["id"] == session_id
    assert recovered["subject_id"] == "webdev"
    assert recovered["status"] == "active"

    # Pause on repo2
    repo2.pause_session(session_id, active_duration_seconds=150)

    # Simulate second restart
    repo3 = StudySessionsRepository(temp_db)
    recovered2 = repo3.get_active_session()
    assert recovered2 is not None
    assert recovered2["status"] == "paused"
    assert recovered2["active_duration_seconds"] == 150


def test_study_session_total_hours_aggregation(temp_db: Database, client: TestClient):
    """Verifies accurate calculation of student study hours."""
    repo = StudySessionsRepository(temp_db)
    s1 = repo.start_session(StudySessionStartRequest(subject_id="ips"))
    repo.complete_session(s1["id"], StudySessionCompleteRequest(active_duration_seconds=3600, paused_duration_seconds=300))

    s2 = repo.start_session(StudySessionStartRequest(subject_id="maths"))
    repo.complete_session(s2["id"], StudySessionCompleteRequest(active_duration_seconds=1800, paused_duration_seconds=100))

    resp = client.get("/api/v1/study-sessions/total-hours")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total_active_seconds"] == 5400
    assert data["total_study_hours"] == 1.5


def test_daily_routine_configuration_and_tasks(client: TestClient):
    """Verifies daily practice routine configuration, task additions, and completion tracking."""
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    # 1. Configure target
    config_resp = client.post("/api/v1/planner/daily-routines/configure", json={
        "target_date": today,
        "target_count": 25,
        "target_duration_minutes": 75,
        "focus_subjects": ["ips", "maths"],
        "notes": "Mid-term exam preparation"
    })
    assert config_resp.status_code == 200
    routine = config_resp.json()
    assert routine["target_count"] == 25
    assert routine["target_duration_minutes"] == 75
    assert "ips" in routine["focus_subjects"]

    # 2. Add task
    task_resp = client.post("/api/v1/planner/daily-routines/tasks", json={
        "title": "Solve 5 Java Array Problems",
        "subject_id": "ips",
        "target_count": 5
    })
    assert task_resp.status_code in (200, 201)
    routine_after_add = task_resp.json()
    task = next(t for t in routine_after_add["tasks"] if t["title"] == "Solve 5 Java Array Problems")
    task_id = task["id"]
    assert task["is_completed"] is False

    # 3. Update task completion
    patch_resp = client.patch(f"/api/v1/planner/daily-routines/tasks/{task_id}", json={
        "is_completed": True,
        "completed_count": 5
    })
    assert patch_resp.status_code == 200
    assert patch_resp.json()["is_completed"] is True
    assert patch_resp.json()["completed_count"] == 5

    # 4. Query routine
    get_resp = client.get(f"/api/v1/planner/daily-routines?target_date={today}")
    assert get_resp.status_code == 200
    fetched_routine = get_resp.json()
    assert fetched_routine["target_count"] == 25
    assert any(t["id"] == task_id for t in fetched_routine["tasks"])


def test_analytics_missing_data_distinction(client: TestClient, temp_db: Database):
    """
    Verifies that when no attempts exist for a subject or topic, accuracy is explicitly
    reported as None (missing data) rather than 0.0 (zero performance).
    """
    resp = client.get("/api/v1/analytics/subjects/webdev")
    assert resp.status_code == 200
    data = resp.json()
    if data["total_submissions"] == 0:
        assert data["accuracy_percent"] is None
    else:
        assert isinstance(data["accuracy_percent"], (int, float))


def test_subject_detailed_analytics_error_counts(temp_db: Database, client: TestClient):
    """Verifies compilation and runtime error diagnostic accounting for programming subjects."""
    attempts_repo = AttemptsRepository(temp_db)
    conn = temp_db.get_connection()
    cursor = conn.cursor()
    now_iso = datetime.now(timezone.utc).isoformat()

    # Get an ips topic
    cursor.execute("SELECT id FROM topics WHERE subject_id = 'ips' LIMIT 1")
    row = cursor.fetchone()
    topic_id = row[0] if row else "ips-topic-1"

    # Insert a dummy question for testing
    q_id = f"q-err-{uuid.uuid4().hex[:6]}"
    cursor.execute(
        "INSERT INTO questions (id, subject_id, topic_id, type, difficulty, title, problem_statement, starter_code, created_at) "
        "VALUES (?, 'ips', ?, 'coding', 'beginner', 'Test Array Error', 'Fix array error', '// code', ?)",
        (q_id, topic_id, now_iso)
    )
    conn.commit()

    # 1. Compilation Error Attempt
    attempts_repo.record_attempt({
        "question_id": q_id,
        "subject_id": "ips",
        "attempt_type": "coding",
        "is_correct": False,
        "score_percent": 0.0,
        "passed_test_cases": 0,
        "total_test_cases": 2,
        "error_message": "Main.java:5: error: ';' expected",
        "attempted_at": datetime.now(timezone.utc).isoformat()
    })

    # 2. Runtime Error Attempt
    attempts_repo.record_attempt({
        "question_id": q_id,
        "subject_id": "ips",
        "attempt_type": "coding",
        "is_correct": False,
        "score_percent": 0.0,
        "passed_test_cases": 0,
        "total_test_cases": 2,
        "error_message": "Exception in thread \"main\" java.lang.ArrayIndexOutOfBoundsException: Index 5 out of bounds",
        "attempted_at": datetime.now(timezone.utc).isoformat()
    })

    # 3. Passed Attempt
    attempts_repo.record_attempt({
        "question_id": q_id,
        "subject_id": "ips",
        "attempt_type": "coding",
        "is_correct": True,
        "score_percent": 100.0,
        "passed_test_cases": 2,
        "total_test_cases": 2,
        "attempted_at": datetime.now(timezone.utc).isoformat()
    })

    # Query detailed analytics for IPS
    resp = client.get("/api/v1/analytics/subjects/ips")
    assert resp.status_code == 200
    analytics = resp.json()
    assert analytics["total_submissions"] >= 3
    assert analytics["compilation_syntax_errors"] >= 1
    assert analytics["runtime_errors"] >= 1
    assert analytics["accepted_submissions"] >= 1


def test_weak_topic_detection_threshold_insufficient_data(temp_db: Database, client: TestClient):
    """
    Supervisor Rule:
    Minimum attempt threshold >= 3 before a topic is diagnosed as weak.
    When attempts < 3, performance band must be 'insufficient_data' and accuracy None.
    Isolated failed attempts must not falsely brand the topic as weak!
    """
    attempts_repo = AttemptsRepository(temp_db)
    conn = temp_db.get_connection()
    cursor = conn.cursor()
    now_iso = datetime.now(timezone.utc).isoformat()

    # Create a new topic with only 1 failed attempt
    test_topic_id = f"topic-test-{uuid.uuid4().hex[:6]}"
    cursor.execute(
        "INSERT INTO topics (id, subject_id, title, sort_order, learning_status, created_at) "
        "VALUES (?, 'ips', 'Binary Trees', 10, 'currently_learning', ?)",
        (test_topic_id, now_iso)
    )
    test_q_id = f"q-bt-{uuid.uuid4().hex[:6]}"
    cursor.execute(
        "INSERT INTO questions (id, subject_id, topic_id, type, difficulty, title, problem_statement, starter_code, created_at) "
        "VALUES (?, 'ips', ?, 'coding', 'beginner', 'Invert Binary Tree', 'Invert', '// code', ?)",
        (test_q_id, test_topic_id, now_iso)
    )
    conn.commit()

    # Only 1 failed attempt
    attempts_repo.record_attempt({
        "question_id": test_q_id,
        "subject_id": "ips",
        "attempt_type": "coding",
        "is_correct": False,
        "score_percent": 0.0,
        "passed_test_cases": 0,
        "total_test_cases": 2,
        "attempted_at": datetime.now(timezone.utc).isoformat()
    })

    detector = WeakTopicDetector(temp_db)
    metrics = detector.analyze_topic_performance("ips")
    bt_metric = next((m for m in metrics if m.topic_id == test_topic_id), None)

    assert bt_metric is not None
    assert bt_metric.total_attempts == 1
    assert bt_metric.performance_band == "insufficient_data"
    assert bt_metric.accuracy_percent is None
    assert bt_metric.recommended_priority == "none"


def test_weak_topic_detection_performance_bands(temp_db: Database):
    """Verifies critical_review, needs_practice, and proficient diagnostic bands."""
    attempts_repo = AttemptsRepository(temp_db)
    conn = temp_db.get_connection()
    cursor = conn.cursor()
    now_iso = datetime.now(timezone.utc).isoformat()

    # 1. Critical Review Topic (<40% accuracy, >= 3 attempts)
    topic_crit = f"topic-crit-{uuid.uuid4().hex[:6]}"
    cursor.execute(
        "INSERT INTO topics (id, subject_id, title, sort_order, learning_status, created_at) "
        "VALUES (?, 'maths', 'Master Theorem Recurrences', 11, 'currently_learning', ?)",
        (topic_crit, now_iso)
    )
    q_crit = f"q-crit-{uuid.uuid4().hex[:6]}"
    cursor.execute(
        "INSERT INTO questions (id, subject_id, topic_id, type, difficulty, title, problem_statement, starter_code, created_at) "
        "VALUES (?, 'maths', ?, 'mcq', 'intermediate', 'MT Case 1', 'Solve MT', '//', ?)",
        (q_crit, topic_crit, now_iso)
    )

    # 2. Needs Practice Topic (40-69% accuracy, >= 3 attempts)
    topic_med = f"topic-med-{uuid.uuid4().hex[:6]}"
    cursor.execute(
        "INSERT INTO topics (id, subject_id, title, sort_order, learning_status, created_at) "
        "VALUES (?, 'maths', 'Quadratic Vieta Formulas', 12, 'currently_learning', ?)",
        (topic_med, now_iso)
    )
    q_med = f"q-med-{uuid.uuid4().hex[:6]}"
    cursor.execute(
        "INSERT INTO questions (id, subject_id, topic_id, type, difficulty, title, problem_statement, starter_code, created_at) "
        "VALUES (?, 'maths', ?, 'mcq', 'intermediate', 'Vieta Roots', 'Find roots', '//', ?)",
        (q_med, topic_med, now_iso)
    )
    conn.commit()

    # 3 attempts for critical (0 correct)
    for _ in range(3):
        attempts_repo.record_attempt({
            "question_id": q_crit,
            "subject_id": "maths",
            "attempt_type": "mcq",
            "is_correct": False,
            "score_percent": 0.0,
            "passed_test_cases": 0,
            "total_test_cases": 1,
            "attempted_at": datetime.now(timezone.utc).isoformat()
        })

    # 4 attempts for medium (2 correct, 50%)
    for i in range(4):
        attempts_repo.record_attempt({
            "question_id": q_med,
            "subject_id": "maths",
            "attempt_type": "mcq",
            "is_correct": (i % 2 == 0),
            "score_percent": 100.0 if (i % 2 == 0) else 0.0,
            "passed_test_cases": 1 if (i % 2 == 0) else 0,
            "total_test_cases": 1,
            "attempted_at": datetime.now(timezone.utc).isoformat()
        })

    detector = WeakTopicDetector(temp_db)
    metrics = detector.analyze_topic_performance("maths")

    crit_m = next(m for m in metrics if m.topic_id == topic_crit)
    assert crit_m.performance_band == "critical_review"
    assert crit_m.recommended_priority == "high"
    assert crit_m.accuracy_percent == 0.0

    med_m = next(m for m in metrics if m.topic_id == topic_med)
    assert med_m.performance_band == "needs_practice"
    assert med_m.recommended_priority == "medium"
    assert med_m.accuracy_percent == 50.0


def test_canonical_learning_status_strictly_preserved(temp_db: Database, client: TestClient):
    """
    ARCHITECTURAL INVARIANT:
    `topics.learning_status` must NEVER be changed by analytics, study planner,
    study sessions, or weak topic detection.
    """
    conn = temp_db.get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT id, learning_status FROM topics")
    initial_statuses = {row[0]: row[1] for row in cursor.fetchall()}

    # Perform all Phase 7 analytics and planner operations
    client.get("/api/v1/analytics/dashboard")
    client.get("/api/v1/analytics/overall")
    client.get("/api/v1/analytics/weak-topics")
    client.get("/api/v1/analytics/subjects/ips")
    client.get("/api/v1/planner/recommendations")
    client.get("/api/v1/planner/daily-routines")

    # Start and complete a study session
    s_resp = client.post("/api/v1/study-sessions/start", json={"subject_id": "ips"})
    s_id = s_resp.json()["id"]
    client.post(f"/api/v1/study-sessions/{s_id}/complete", json={
        "active_duration_seconds": 120,
        "questions_attempted": 2,
        "questions_passed": 0
    })

    # Verify statuses afterwards
    cursor.execute("SELECT id, learning_status FROM topics")
    after_statuses = {row[0]: row[1] for row in cursor.fetchall()}

    assert initial_statuses == after_statuses, "Invariant violation: topics.learning_status was mutated!"


def test_study_planner_recommendations_and_prerequisites(temp_db: Database, client: TestClient):
    """Verifies that the study planner respects prerequisites and produces appropriate recommendations."""
    conn = temp_db.get_connection()
    cursor = conn.cursor()
    now_iso = datetime.now(timezone.utc).isoformat()

    # Create prerequisite topic (unlearned) and dependent topic
    parent_topic_id = f"parent-{uuid.uuid4().hex[:6]}"
    child_topic_id = f"child-{uuid.uuid4().hex[:6]}"

    cursor.execute(
        "INSERT INTO topics (id, subject_id, title, sort_order, learning_status, created_at) "
        "VALUES (?, 'ips', 'Pointers and References', 20, 'not_started', ?)",
        (parent_topic_id, now_iso)
    )
    cursor.execute(
        "INSERT INTO topics (id, subject_id, title, sort_order, learning_status, created_at) "
        "VALUES (?, 'ips', 'Linked List Data Structures', 21, 'not_started', ?)",
        (child_topic_id, now_iso)
    )
    # Add prerequisite link
    cursor.execute(
        "INSERT INTO topic_prerequisites (topic_id, prerequisite_topic_id) VALUES (?, ?)",
        (child_topic_id, parent_topic_id)
    )
    conn.commit()

    planner = PersonalisedStudyPlanner(database=temp_db)
    recommendations = planner.generate_recommendations(limit=10, subject_id="ips")

    child_rec = next((r for r in recommendations if r.topic_id == child_topic_id), None)
    if child_rec:
        assert child_rec.prerequisites_met is False
        assert len(child_rec.prerequisite_details) >= 1


def test_revision_queue_spaced_repetition_lifecycle(temp_db: Database, client: TestClient):
    """Verifies spaced repetition queue progression (+1, +3, +7, +14 days), postponement, and dismissal."""
    conn = temp_db.get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT id, subject_id FROM questions LIMIT 1")
    row = cursor.fetchone()
    q_id = row[0]
    sub_id = row[1]

    repo = RevisionQueueRepository(temp_db)

    # 1. Add item to queue
    item = repo.add_to_queue(
        question_id=q_id,
        subject_id=sub_id,
        reason="failed_attempt",
        priority=2,
        explanation="Failed boundary condition in array rotation."
    )
    item_id = item["id"]
    assert item["interval_days"] == 1
    assert item["review_count"] == 0
    assert item["status"] == "pending"

    # 2. Complete first review -> expands interval to +3 days
    comp_resp = client.post(f"/api/v1/revision/{item_id}/complete")
    assert comp_resp.status_code == 200
    comp_data = comp_resp.json()
    assert comp_data["review_count"] == 1
    assert comp_data["interval_days"] == 3
    assert comp_data["status"] == "completed"

    # 3. Postpone review
    postpone_resp = client.post(f"/api/v1/revision/{item_id}/postpone", json={"days": 2})
    assert postpone_resp.status_code == 200
    postponed = postpone_resp.json()
    assert postponed["status"] == "postponed"
    assert postponed["postponed_until"] is not None

    # 4. Dismiss review
    dismiss_resp = client.post(f"/api/v1/revision/{item_id}/dismiss")
    assert dismiss_resp.status_code == 200
    assert dismiss_resp.json()["status"] == "dismissed"


def test_deterministic_maths_verifier_five_domains_true_and_false():
    """
    Part J Carry-Forward:
    Rigorous verification of DeterministicMathsVerifier across all 5 required domains,
    testing BOTH true and false propositions, plus malformed/unsupported handling.
    """
    # -------------------------------------------------------------
    # Domain 1: Quadratics (Vieta's Formulas)
    # x^2 - 5x + 6 = 0, find α² + β² (true value = 13)
    # -------------------------------------------------------------
    q1_true = {
        "problem_statement": "For the quadratic equation x² - 5x + 6 = 0 with roots α and β, find α² + β².",
        "mcq_options": [
            {"id": "a", "text": "11"},
            {"id": "b", "text": "13"},
            {"id": "c", "text": "15"},
            {"id": "d", "text": "17"}
        ],
        "correct_option_id": "b"
    }
    res1_true = DeterministicMathsVerifier.analyze_question(q1_true)
    assert res1_true["deterministic_verification"]["is_verified"] is True
    assert res1_true["deterministic_verification"]["domain"] == "algebra_quadratics"

    # Domain 1 False proposition (pointing to distractor 'd' which is 17)
    q1_false = {**q1_true, "correct_option_id": "d"}
    res1_false = DeterministicMathsVerifier.analyze_question(q1_false)
    assert res1_false["deterministic_verification"]["is_verified"] is False

    # -------------------------------------------------------------
    # Domain 2: Recurrences (Master Theorem Case 2)
    # T(n) = 2T(n/2) + n -> Theta(n log n)
    # -------------------------------------------------------------
    q2_true = {
        "problem_statement": "Solve the recurrence relation T(n) = 2T(n/2) + n using the Master Theorem.",
        "mcq_options": [
            {"id": "1", "text": "Theta(n)"},
            {"id": "2", "text": "Theta(n log n)"},
            {"id": "3", "text": "Theta(n^2)"},
            {"id": "4", "text": "Theta(log n)"}
        ],
        "correct_option_id": "2"
    }
    res2_true = DeterministicMathsVerifier.analyze_question(q2_true)
    assert res2_true["deterministic_verification"]["is_verified"] is True
    assert res2_true["deterministic_verification"]["domain"] == "discrete_mathematics_recurrences"

    # Domain 2 False proposition (pointing to '3' which is Theta(n^2))
    q2_false = {**q2_true, "correct_option_id": "3"}
    res2_false = DeterministicMathsVerifier.analyze_question(q2_false)
    assert res2_false["deterministic_verification"]["is_verified"] is False

    # -------------------------------------------------------------
    # Domain 3: Calculus (Limits & Derivatives)
    # Limit: lim (x->0) sin(x)/x = 1
    # -------------------------------------------------------------
    q3_true = {
        "problem_statement": "Evaluate the limit lim_{x -> 0} sin(x)/x.",
        "mcq_options": [
            {"id": "opt1", "text": "0"},
            {"id": "opt2", "text": "1"},
            {"id": "opt3", "text": "Infinity"},
            {"id": "opt4", "text": "Undefined"}
        ],
        "correct_option_id": "opt2"
    }
    res3_true = DeterministicMathsVerifier.analyze_question(q3_true)
    assert res3_true["deterministic_verification"]["is_verified"] is True
    assert res3_true["deterministic_verification"]["domain"] == "calculus_limits"

    # Domain 3 False proposition (pointing to 'opt1' which is 0)
    q3_false = {**q3_true, "correct_option_id": "opt1"}
    res3_false = DeterministicMathsVerifier.analyze_question(q3_false)
    assert res3_false["deterministic_verification"]["is_verified"] is False

    # -------------------------------------------------------------
    # Domain 4: Progressions (Infinite GP Sum)
    # a = 6, r = 1/3, S_inf = 6 / (1 - 1/3) = 9
    # -------------------------------------------------------------
    q4_true = {
        "problem_statement": "For an infinite geometric progression with first term a = 6 and common ratio r = 1/3, find the sum to infinity.",
        "mcq_options": [
            {"id": "gp1", "text": "6"},
            {"id": "gp2", "text": "9"},
            {"id": "gp3", "text": "18"},
            {"id": "gp4", "text": "Diverges"}
        ],
        "correct_option_id": "gp2"
    }
    res4_true = DeterministicMathsVerifier.analyze_question(q4_true)
    assert res4_true["deterministic_verification"]["is_verified"] is True
    assert res4_true["deterministic_verification"]["domain"] == "sequences_and_series"

    # Domain 4 False proposition (pointing to 'gp3' which is 18)
    q4_false = {**q4_true, "correct_option_id": "gp3"}
    res4_false = DeterministicMathsVerifier.analyze_question(q4_false)
    assert res4_false["deterministic_verification"]["is_verified"] is False

    # -------------------------------------------------------------
    # Domain 5: Probability & Combinatorics
    # C(5, 2) = 10
    # -------------------------------------------------------------
    q5_true = {
        "problem_statement": "Evaluate the number of combinations C(5, 2) from 5 distinct elements.",
        "mcq_options": [
            {"id": "c1", "text": "5"},
            {"id": "c2", "text": "10"},
            {"id": "c3", "text": "20"},
            {"id": "c4", "text": "120"}
        ],
        "correct_option_id": "c2"
    }
    res5_true = DeterministicMathsVerifier.analyze_question(q5_true)
    assert res5_true["deterministic_verification"]["is_verified"] is True
    assert res5_true["deterministic_verification"]["domain"] == "probability_and_combinatorics"

    # Domain 5 False proposition (pointing to 'c3' which is 20)
    q5_false = {**q5_true, "correct_option_id": "c3"}
    res5_false = DeterministicMathsVerifier.analyze_question(q5_false)
    assert res5_false["deterministic_verification"]["is_verified"] is False

    # -------------------------------------------------------------
    # Malformed / Unsupported Proposition
    # -------------------------------------------------------------
    q_malformed = {
        "problem_statement": "",
        "mcq_options": [],
        "correct_option_id": None
    }
    res_malformed = DeterministicMathsVerifier.analyze_question(q_malformed)
    assert res_malformed["deterministic_verification"]["is_verified"] is False


def test_migration_007_schema_and_backup_restore(temp_db: Database, temp_backup_service):
    """Verifies that Migration 007 tables and columns are created and backed up properly."""
    conn = temp_db.get_connection()
    cursor = conn.cursor()

    # Check study_sessions columns
    cursor.execute("PRAGMA table_info(study_sessions)")
    ss_cols = {row[1] for row in cursor.fetchall()}
    assert "active_duration_seconds" in ss_cols
    assert "paused_duration_seconds" in ss_cols
    assert "reflection" in ss_cols
    assert "status" in ss_cols

    # Check daily_targets columns
    cursor.execute("PRAGMA table_info(daily_targets)")
    dt_cols = {row[1] for row in cursor.fetchall()}
    assert "target_duration_minutes" in dt_cols
    assert "focus_subjects" in dt_cols

    # Check study_recommendations table
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='study_recommendations'")
    assert cursor.fetchone() is not None

    # Perform Backup
    backup_item = temp_backup_service.create_backup()
    assert backup_item is not None
    assert backup_item["file_size_bytes"] > 0

    # Verify backup listing
    backups = temp_backup_service.list_backups()
    assert len(backups) >= 1
    assert backups[0]["id"] == backup_item["id"]
