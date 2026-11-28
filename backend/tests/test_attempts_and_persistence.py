import pytest
from pathlib import Path
from app.database.connection import Database
from app.database.repositories.attempts import AttemptsRepository
from app.models.schemas import AttemptCreate

def test_multiple_attempts_and_historical_preservation(temp_db: Database):
    """
    Test 7 & 8: Recording multiple attempts for the same question.
    CRITICAL: Attempts must be append-only. A new attempt must create a new
    database record. Never overwrite or delete a previous submission.
    """
    repo = AttemptsRepository(temp_db)
    question_id = "q-ips-4"
    subject_id = "ips"

    # Attempt 1: Failed submission (syntax error / failing tests)
    att1 = repo.record_attempt(
        AttemptCreate(
            question_id=question_id,
            subject_id=subject_id,
            attempt_type="coding",
            submitted_code="class Solution { public int majorityElement(int[] n) { return 0; } }",
            is_correct=False,
            score_percent=33.3,
            passed_test_cases=1,
            total_test_cases=3,
            test_results=[
                {"case": 1, "passed": False, "got": "0", "expected": "3"},
                {"case": 2, "passed": False, "got": "0", "expected": "2"},
                {"case": 3, "passed": True, "got": "0", "expected": "0"}
            ],
            runtime_ms=4.2,
            memory_mb=42.1,
            error_message="Test case 1 & 2 failed output verification."
        )
    )

    # Attempt 2: Improved submission, but wrong edge case
    att2 = repo.record_attempt(
        AttemptCreate(
            question_id=question_id,
            subject_id=subject_id,
            attempt_type="coding",
            submitted_code="class Solution { public int majorityElement(int[] n) { return n[0]; } }",
            is_correct=False,
            score_percent=66.7,
            passed_test_cases=2,
            total_test_cases=3,
            test_results=[
                {"case": 1, "passed": True, "got": "3", "expected": "3"},
                {"case": 2, "passed": True, "got": "2", "expected": "2"},
                {"case": 3, "passed": False, "got": "2", "expected": "1"}
            ],
            runtime_ms=3.8,
            memory_mb=41.5
        )
    )

    # Attempt 3: Fully correct Boyer-Moore algorithm
    att3 = repo.record_attempt(
        AttemptCreate(
            question_id=question_id,
            subject_id=subject_id,
            attempt_type="coding",
            submitted_code="class Solution { public int majorityElement(int[] nums) { int count = 0, cand = 0; for(int x:nums){ if(count==0) cand=x; count+=(x==cand)?1:-1; } return cand; } }",
            is_correct=True,
            score_percent=100.0,
            passed_test_cases=3,
            total_test_cases=3,
            test_results=[
                {"case": 1, "passed": True},
                {"case": 2, "passed": True},
                {"case": 3, "passed": True}
            ],
            runtime_ms=2.9,
            memory_mb=40.8
        )
    )

    # Verify all 3 attempts have unique IDs
    assert att1["id"] != att2["id"]
    assert att2["id"] != att3["id"]

    # Retrieve all attempts for this question
    history = repo.get_by_question(question_id)
    assert len(history) == 3

    # Verify historical preservation: original code and scores from attempt 1 & 2 are intact
    assert history[2]["id"] == att1["id"]
    assert history[2]["submitted_code"] == "class Solution { public int majorityElement(int[] n) { return 0; } }"
    assert history[2]["is_correct"] is False
    assert history[2]["passed_test_cases"] == 1

    assert history[1]["id"] == att2["id"]
    assert history[1]["is_correct"] is False
    assert history[1]["passed_test_cases"] == 2

    assert history[0]["id"] == att3["id"]
    assert history[0]["is_correct"] is True
    assert history[0]["passed_test_cases"] == 3

def test_persistence_across_backend_restart_and_recovery(tmp_path: Path):
    """
    Test 9 & 13: Persistence after backend restart and recovery.
    Simulates complete shutdown of the database connection, process exit,
    and reopening the database to verify zero data loss.
    """
    db_file = tmp_path / "restart_test.sqlite"
    
    # 1. Start session 1: create DB, run migrations, record attempt
    db1 = Database(db_path=db_file)
    from app.database.migrations.runner import MigrationRunner
    MigrationRunner(db1).run_migrations()
    
    repo1 = AttemptsRepository(db1)
    recorded = repo1.record_attempt(
        AttemptCreate(
            question_id="q-math-7",
            subject_id="maths",
            attempt_type="mcq",
            selected_option_id="B",
            is_correct=True,
            score_percent=100.0
        )
    )
    attempt_id = recorded["id"]
    
    # 2. Hard shutdown: close DB connection cleanly
    db1.close()
    
    # 3. Simulate process restart: open brand new Database instance pointing to same file
    db2 = Database(db_path=db_file)
    
    # Run integrity check on restart
    is_ok, msgs = db2.check_integrity()
    assert is_ok is True, f"Integrity check failed: {msgs}"
    
    # Check that recorded attempt persisted untouched
    repo2 = AttemptsRepository(db2)
    recovered = repo2.get_by_id(attempt_id)
    assert recovered is not None
    assert recovered["id"] == attempt_id
    assert recovered["question_id"] == "q-math-7"
    assert recovered["selected_option_id"] == "B"
    assert recovered["is_correct"] is True
    
    db2.close()

def test_append_only_direct_sql_protection(temp_db: Database):
    """
    CRITICAL SECURITY CHECK:
    Verifies that attempts table is protected against direct SQL UPDATE and DELETE operations
    via database-level triggers (trg_prevent_attempts_update and trg_prevent_attempts_delete).
    Even with raw SQL execution on the connection, mutations MUST be aborted.
    """
    import sqlite3
    repo = AttemptsRepository(temp_db)
    
    # 1. Insert a legitimate attempt
    rec = repo.record_attempt(
        AttemptCreate(
            question_id="q-ips-4",
            subject_id="ips",
            attempt_type="coding",
            submitted_code="class Solution { public int majorityElement(int[] nums) { return 3; } }",
            is_correct=True,
            score_percent=100.0,
            passed_test_cases=3,
            total_test_cases=3
        )
    )
    attempt_id = rec["id"]
    
    # 2. Attempt direct SQL UPDATE on the row
    conn = temp_db.get_connection()
    with pytest.raises(sqlite3.DatabaseError) as exc_update:
        conn.execute(
            "UPDATE attempts SET is_correct = 0, score_percent = 0.0 WHERE id = ?",
            (attempt_id,)
        )
    assert "Attempts table is strictly append-only: UPDATE operations are forbidden" in str(exc_update.value)

    # 3. Attempt direct SQL DELETE on the row
    with pytest.raises(sqlite3.DatabaseError) as exc_delete:
        conn.execute(
            "DELETE FROM attempts WHERE id = ?",
            (attempt_id,)
        )
    assert "Attempts table is strictly append-only: DELETE operations are forbidden" in str(exc_delete.value)

    # 4. Verify the attempt row remains completely unmodified and preserved
    persisted = repo.get_by_id(attempt_id)
    assert persisted is not None
    assert persisted["is_correct"] is True
    assert persisted["score_percent"] == 100.0


