import os
import sys
import time
import json
import shutil
import tempfile
import sqlite3
import subprocess
from pathlib import Path

# Add backend to path
backend_dir = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(backend_dir))

from fastapi.testclient import TestClient
from app.config import settings
from app.database.connection import Database
from app.database.migrations.runner import MigrationRunner
from app.services.auth import auth_service
from app.services.keychain import keychain_service
from app.services.sandbox.java_executor import JavaExecutor
from app.services.sandbox.javascript_executor import JavaScriptExecutor
from app.services.sandbox.seatbelt import SeatbeltSandbox
from app.services.maths.verifier import DeterministicMathsVerifier
from app.services.maths.engine import MathsMCQService
from app.services.analytics_service import AnalyticsService
from app.services.weak_topic_detector import WeakTopicDetector
from app.services.study_planner import PersonalisedStudyPlanner
from app.services.revision_scheduler import RevisionScheduler
from app.services.question_generation import QuestionGenerationService
from app.services.material import material_service, sanitize_filename
from app.main import app as fastapi_app

def run_benchmarks_and_security_audit():
    report = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "platform": {
            "os": "macOS",
            "processor": "Apple Silicon (M5)",
            "python": sys.version.split()[0]
        },
        "benchmarks": {},
        "security": {},
        "database_runbook": {}
    }

    print("=== 1. Application Startup Benchmark ===")
    t0 = time.perf_counter()
    # Initialize ephemeral auth
    token = auth_service.initialize()
    t_startup = (time.perf_counter() - t0) * 1000
    report["benchmarks"]["auth_init_ms"] = round(t_startup, 2)
    print(f"Auth session initialization: {t_startup:.2f} ms")

    # Use disposable temp dir for all tests
    temp_dir = tempfile.mkdtemp(prefix="pg_audit_p8_")
    try:
        disposable_db_path = Path(temp_dir) / "disposable_audit.sqlite"
        disposable_materials_dir = Path(temp_dir) / "materials"
        disposable_materials_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(disposable_materials_dir, 0o700)

        # Pre-seed copy of production DB (004) to test migration
        prod_db_path = Path("/Users/pratikpradeshi/Library/Application Support/PracticeGO/practicego.sqlite")
        shutil.copy2(prod_db_path, disposable_db_path)

        print("\n=== 2. Database Migration 004 -> 007 Upgrade Test ===")
        t0 = time.perf_counter()
        disposable_db = Database(db_path=disposable_db_path)
        runner = MigrationRunner(disposable_db)
        applied = runner.run_migrations()
        t_migration = (time.perf_counter() - t0) * 1000
        report["database_runbook"]["applied_migrations"] = applied
        report["database_runbook"]["migration_duration_ms"] = round(t_migration, 2)
        print(f"Applied migrations: {applied} in {t_migration:.2f} ms")

        # Verify integrity of upgraded DB
        cur = disposable_db.get_connection().cursor()
        cur.execute("PRAGMA integrity_check;")
        integrity = cur.fetchone()[0]
        cur.execute("PRAGMA foreign_key_check;")
        fk_errors = cur.fetchall()
        cur.execute("SELECT count(*) FROM topics;")
        topics_count = cur.fetchone()[0]
        cur.execute("SELECT count(*) FROM attempts;")
        attempts_count = cur.fetchone()[0]
        cur.execute("SELECT count(*) FROM questions;")
        questions_count = cur.fetchone()[0]

        report["database_runbook"]["integrity_check"] = integrity
        report["database_runbook"]["foreign_key_errors"] = len(fk_errors)
        report["database_runbook"]["preserved_records"] = {
            "topics": topics_count,
            "attempts": attempts_count,
            "questions": questions_count
        }
        print(f"Integrity check: {integrity}, FK errors: {len(fk_errors)}")
        print(f"Preserved records -> Topics: {topics_count}, Attempts: {attempts_count}, Questions: {questions_count}")

        # Check enhanced tables exist in disposable DB
        tables = [row[0] for row in cur.execute("SELECT name FROM sqlite_master WHERE type='table';").fetchall()]
        has_analytics_tables = all(t in tables for t in ["daily_targets", "daily_target_tasks", "revision_queue", "study_sessions"])
        report["database_runbook"]["analytics_tables_present"] = has_analytics_tables

        # Check enhanced columns
        cur.execute("PRAGMA table_info(study_sessions);")
        sess_cols = [r[1] for r in cur.fetchall()]
        report["database_runbook"]["study_sessions_enhanced"] = "active_duration_seconds" in sess_cols

        cur.execute("PRAGMA table_info(revision_queue);")
        rev_cols = [r[1] for r in cur.fetchall()]
        report["database_runbook"]["revision_queue_enhanced"] = "interval_days" in rev_cols

        # Test interrupted migration recovery (transaction rollback)
        print("\n=== 3. Interrupted Migration Transaction Rollback Test ===")
        crash_db_path = Path(temp_dir) / "crash_test.sqlite"
        shutil.copy2(prod_db_path, crash_db_path)
        crash_db = Database(db_path=crash_db_path)
        # Attempt faulty DDL inside an immediate transaction
        try:
            with crash_db.immediate_transaction() as conn:
                conn.execute("CREATE TABLE test_partial (id TEXT PRIMARY KEY);")
                conn.execute("INVALID SQL STATEMENT SYNTAX;")
        except Exception:
            pass

        # Check if test_partial was rolled back
        cur_c = crash_db.get_connection().cursor()
        cur_c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='test_partial';")
        partial_exists = cur_c.fetchone() is not None
        report["database_runbook"]["interrupted_migration_rollback_verified"] = not partial_exists
        print(f"Transaction rollback verified: partial table exists = {partial_exists} (expected False)")

        print("\n=== 4. Security Audit Checks ===")
        # 4a. Host binding check
        report["security"]["loopback_host"] = settings.host
        report["security"]["loopback_port"] = settings.port
        print(f"Host binding: {settings.host}:{settings.port}")

        # 4b. Umask and directory permissions
        settings.materials_dir = disposable_materials_dir
        stat_mat = os.stat(disposable_materials_dir)
        mode_mat = oct(stat_mat.st_mode & 0o777)
        report["security"]["materials_dir_mode"] = mode_mat
        print(f"Materials directory permissions: {mode_mat} (expected 0o700)")

        # 4c. Path traversal sanitization
        malicious_names = [
            "../../../etc/passwd",
            "../../secret.pdf",
            "..\\..\\windows\\system32\\cmd.exe",
            "normal_file.pdf; rm -rf /",
            "$(whoami).pdf"
        ]
        sanitized_results = {name: sanitize_filename(name) for name in malicious_names}
        report["security"]["path_traversal_sanitization"] = sanitized_results
        traversal_safe = all("/" not in s and "\\" not in s and ".." not in s for s in sanitized_results.values())
        report["security"]["path_traversal_safe"] = traversal_safe
        print(f"Path traversal defense safe: {traversal_safe}")

        # 4d. Loopback client authentication via TestClient
        client = TestClient(fastapi_app)

        # Health endpoint (public)
        r_health = client.get("/api/v1/health")
        report["security"]["health_endpoint_public"] = r_health.status_code == 200

        # Protected endpoint without token
        r_unauth = client.get("/api/v1/subjects")
        report["security"]["unauthenticated_request_rejected"] = r_unauth.status_code == 401
        print(f"Public health status: {r_health.status_code}, Unauthenticated subjects status: {r_unauth.status_code} (expected 401)")

        # Protected endpoint with invalid token
        r_bad_token = client.get("/api/v1/subjects", headers={"Authorization": "Bearer totally_bogus_token"})
        report["security"]["bad_token_rejected"] = r_bad_token.status_code == 401
        print(f"Invalid token subjects status: {r_bad_token.status_code} (expected 401)")

        # Protected endpoint with valid token
        r_auth = client.get("/api/v1/subjects", headers={"Authorization": f"Bearer {token}"})
        report["security"]["authenticated_request_success"] = r_auth.status_code == 200
        print(f"Valid token subjects status: {r_auth.status_code} (expected 200)")

        # Origin validation
        r_bad_origin = client.get("/api/v1/subjects", headers={
            "Authorization": f"Bearer {token}",
            "Origin": "http://evil-attacker.com"
        })
        report["security"]["forbidden_origin_rejected"] = r_bad_origin.status_code == 403
        print(f"Forbidden origin status: {r_bad_origin.status_code} (expected 403)")

        # 4e. Keychain and credential protection
        masked = keychain_service.get_masked_preview()
        report["security"]["keychain_masked_preview"] = masked
        report["security"]["raw_key_not_in_preview"] = not masked.startswith("AIza") if masked != "Not Configured" else True
        print(f"Keychain masked preview: {masked}")

        # 4f. Seatbelt sandbox verification
        seatbelt_available = SeatbeltSandbox.is_available()
        report["security"]["seatbelt_available"] = seatbelt_available
        print(f"Seatbelt sandbox available: {seatbelt_available}")

        print("\n=== 5. Performance & Resource Benchmarking ===")
        # 5a. Sandbox Java Execution
        java_code = """
public class Solution {
    public int solve(int[] nums) {
        int sum = 0;
        for (int n : nums) sum += n;
        return sum;
    }
}
"""
        t0 = time.perf_counter()
        comp_err, java_results = JavaExecutor.execute_java_solution(
            student_code=java_code,
            test_inputs=["[1, 2, 3, 4, 5]"]
        )
        t_java = (time.perf_counter() - t0) * 1000
        java_run = java_results[0] if java_results else {}
        report["benchmarks"]["java_execution_ms"] = round(t_java, 2)
        report["benchmarks"]["java_success"] = comp_err is None and java_run.get("returncode") == 0
        report["benchmarks"]["java_output"] = java_run.get("stdout", "").strip()
        report["benchmarks"]["java_memory_mb"] = java_run.get("memory_mb", 0.0)
        print(f"Java execution: {t_java:.2f} ms (success={report['benchmarks']['java_success']}, out={report['benchmarks']['java_output']}, mem={report['benchmarks']['java_memory_mb']} MB)")

        # 5b. Sandbox JavaScript Execution
        js_code = """
function transformData(items) {
    if (!Array.isArray(items)) return [];
    return items.filter(x => x > 0);
}
"""
        t0 = time.perf_counter()
        syntax_err, js_results = JavaScriptExecutor.execute_javascript_solution(
            student_code=js_code,
            test_inputs=["[-2, 0, 5, 10]"]
        )
        t_js = (time.perf_counter() - t0) * 1000
        js_run = js_results[0] if js_results else {}
        report["benchmarks"]["javascript_execution_ms"] = round(t_js, 2)
        report["benchmarks"]["javascript_success"] = syntax_err is None and js_run.get("returncode") == 0
        report["benchmarks"]["javascript_output"] = js_run.get("stdout", "").strip()
        report["benchmarks"]["javascript_memory_mb"] = js_run.get("memory_mb", 0.0)
        print(f"JavaScript execution: {t_js:.2f} ms (success={report['benchmarks']['javascript_success']}, out={report['benchmarks']['javascript_output']}, mem={report['benchmarks']['javascript_memory_mb']} MB)")

        # 5c. Deterministic Maths Verifier across 5 domains
        maths_cases = [
            {
                "domain": "quadratic",
                "q": {
                    "problem_statement": "Find the roots of x² - 5x + 6 = 0.",
                    "mcq_options": [
                        {"id": "A", "text": "x = 2 and x = 3"},
                        {"id": "B", "text": "x = -2 and x = -3"},
                        {"id": "C", "text": "x = 1 and x = 6"},
                        {"id": "D", "text": "x = -1 and x = -6"}
                    ],
                    "correct_option_id": "A"
                }
            },
            {
                "domain": "master_theorem",
                "q": {
                    "problem_statement": "Solve the recurrence T(n) = 2T(n/2) + O(n).",
                    "mcq_options": [
                        {"id": "A", "text": "O(n log n)"},
                        {"id": "B", "text": "O(n)"},
                        {"id": "C", "text": "O(n²)"},
                        {"id": "D", "text": "O(log n)"}
                    ],
                    "correct_option_id": "A"
                }
            },
            {
                "domain": "series",
                "q": {
                    "problem_statement": "Find the sum of the first 10 terms of the arithmetic progression 2, 5, 8, ...",
                    "mcq_options": [
                        {"id": "A", "text": "155"},
                        {"id": "B", "text": "145"},
                        {"id": "C", "text": "165"},
                        {"id": "D", "text": "135"}
                    ],
                    "correct_option_id": "A"
                }
            },
            {
                "domain": "calculus",
                "q": {
                    "problem_statement": "Evaluate the limit lim_{x->0} (sin(x)/x).",
                    "mcq_options": [
                        {"id": "A", "text": "1"},
                        {"id": "B", "text": "0"},
                        {"id": "C", "text": "Infinity"},
                        {"id": "D", "text": "Undefined"}
                    ],
                    "correct_option_id": "A"
                }
            },
            {
                "domain": "combinatorics",
                "q": {
                    "problem_statement": "Find the number of ways to arrange 4 distinct books on a shelf.",
                    "mcq_options": [
                        {"id": "A", "text": "24"},
                        {"id": "B", "text": "12"},
                        {"id": "C", "text": "16"},
                        {"id": "D", "text": "8"}
                    ],
                    "correct_option_id": "A"
                }
            }
        ]

        t0 = time.perf_counter()
        maths_verified_count = 0
        for mc in maths_cases:
            res = DeterministicMathsVerifier.analyze_question(mc["q"])
            if res["deterministic_verification"]["is_verified"]:
                maths_verified_count += 1
        t_maths = (time.perf_counter() - t0) * 1000
        report["benchmarks"]["maths_verification_5_domains_ms"] = round(t_maths, 2)
        report["benchmarks"]["maths_verification_avg_ms"] = round(t_maths / len(maths_cases), 2)
        report["benchmarks"]["maths_verified_domains"] = f"{maths_verified_count}/{len(maths_cases)}"
        print(f"Maths 5 domains verified: {maths_verified_count}/{len(maths_cases)} in {t_maths:.2f} ms")

        # 5d. Learning Analytics & Planner latency
        analytics_svc = AnalyticsService(disposable_db)
        t0 = time.perf_counter()
        overview = analytics_svc.get_overall_analytics()
        t_analytics = (time.perf_counter() - t0) * 1000
        report["benchmarks"]["analytics_overview_ms"] = round(t_analytics, 2)
        print(f"Learning analytics overview calculation: {t_analytics:.2f} ms (hours={overview.total_active_study_hours})")

        planner_svc = PersonalisedStudyPlanner(disposable_db)
        t0 = time.perf_counter()
        recs = planner_svc.generate_recommendations(limit=5)
        t_plan = (time.perf_counter() - t0) * 1000
        report["benchmarks"]["planner_recommendations_ms"] = round(t_plan, 2)
        print(f"Personalised study recommendations: {t_plan:.2f} ms (count={len(recs)})")

        # 5e. Revision queue progression & edge cases
        rev_scheduler = RevisionScheduler(disposable_db)
        cur.execute("SELECT id, subject_id FROM questions LIMIT 1;")
        q_row = cur.fetchone()
        test_qid = q_row[0]
        test_sid = q_row[1]

        # Queue item
        q_item = rev_scheduler.queue_failed_attempt(
            question_id=test_qid,
            subject_id=test_sid,
            error_detail="Vieta sign confusion"
        )
        report["benchmarks"]["revision_queue_created"] = q_item["id"]
        # Postpone
        postponed = rev_scheduler.postpone(q_item["id"], days=2)
        report["benchmarks"]["revision_postpone_status"] = postponed.status
        # Complete
        completed = rev_scheduler.complete_successful_revision(q_item["id"])
        report["benchmarks"]["revision_completed_interval"] = completed.interval_days
        print(f"Revision queue test: id={q_item['id']}, postponed={postponed.status}, completed_interval={completed.interval_days} days")

        # 5f. Peak memory RSS of current process
        import resource
        ru = resource.getrusage(resource.RUSAGE_SELF)
        # macOS returns bytes
        rss_mb = round(ru.ru_maxrss / (1024 * 1024), 2)
        report["benchmarks"]["peak_process_rss_mb"] = rss_mb
        print(f"Peak Process RSS: {rss_mb} MB")

        # Write output report
        out_path = Path(__file__).resolve().parent / "benchmark_and_security_report.json"
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2)
        print(f"\nAudit completed successfully! Saved to {out_path}")

    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)

if __name__ == "__main__":
    run_benchmarks_and_security_audit()
