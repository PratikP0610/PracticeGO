"""
Multi-Subject Learning Analytics Service (Phase 7).
Aggregates metrics for:
- IPS Java: coding submissions, syntax errors, runtime errors, repeated errors, topic breakdowns.
- Web Development JavaScript: coding submissions, test success, syntax/runtime errors.
- Mathematics: MCQs attempted, correct/incorrect, unanswered, difficulty breakdown.
- Overall Analytics: active study duration, weekly consistency, accuracy trends.
Explicitly distinguishes missing data (None / insufficient_data) from zero performance.
"""

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from app.database.connection import Database, db as default_db
from app.models.schemas import (
    OverallAnalyticsResponse,
    SubjectDetailedAnalytics,
    TopicPerformanceMetric,
)
from app.services.weak_topic_detector import WeakTopicDetector


class AnalyticsService:
    def __init__(self, database: Optional[Database] = None):
        self.db = database or default_db
        self.detector = WeakTopicDetector(self.db)

    def get_subject_analytics(self, subject_id: str) -> SubjectDetailedAnalytics:
        """Computes comprehensive analytics for a specific academic subject."""
        conn = self.db.get_connection()

        # Get subject details
        s_cur = conn.execute("SELECT id, name FROM subjects WHERE id = ?;", (subject_id,))
        s_row = s_cur.fetchone()
        subject_name = s_row["name"] if s_row else subject_id.upper()

        # Query all attempts for this subject
        cur = conn.execute(
            """
            SELECT 
                COUNT(*) as total_submissions,
                COUNT(DISTINCT question_id) as total_questions_attempted,
                SUM(CASE WHEN is_correct = 1 THEN 1 ELSE 0 END) as accepted_submissions,
                SUM(CASE WHEN is_correct = 0 THEN 1 ELSE 0 END) as incorrect_submissions,
                SUM(CASE WHEN LOWER(error_message) LIKE '%compile%' OR LOWER(error_message) LIKE '%syntax%' OR LOWER(error_message) LIKE '%: error:%' OR LOWER(error_message) LIKE '%syntaxerror%' THEN 1 ELSE 0 END) as syntax_errors,
                SUM(CASE WHEN LOWER(error_message) LIKE '%runtime%' OR LOWER(error_message) LIKE '%exception%' OR LOWER(error_message) LIKE '%typeerror%' OR LOWER(error_message) LIKE '%referenceerror%' THEN 1 ELSE 0 END) as runtime_errors,
                SUM(CASE WHEN attempt_type = 'mcq' AND selected_option_id IS NULL THEN 1 ELSE 0 END) as unanswered_mcqs
            FROM attempts
            WHERE subject_id = ?;
            """,
            (subject_id,)
        )
        row = cur.fetchone()

        total_sub = int(row["total_submissions"] or 0)
        total_q = int(row["total_questions_attempted"] or 0)
        accepted = int(row["accepted_submissions"] or 0)
        incorrect = int(row["incorrect_submissions"] or 0)
        syntax_errs = int(row["syntax_errors"] or 0)
        runtime_errs = int(row["runtime_errors"] or 0)
        unanswered = int(row["unanswered_mcqs"] or 0)

        # Accuracy is None if no submissions exist (distinguishing missing data from 0%)
        accuracy = round((accepted / total_sub) * 100.0, 1) if total_sub > 0 else None

        # Repeated mistakes: count questions with >= 2 failed attempts
        cur_rep = conn.execute(
            """
            SELECT COUNT(*) FROM (
                SELECT question_id
                FROM attempts
                WHERE subject_id = ? AND is_correct = 0
                GROUP BY question_id
                HAVING COUNT(*) >= 2
            );
            """,
            (subject_id,)
        )
        repeated_mistakes = int(cur_rep.fetchone()[0] or 0)

        # Difficulty breakdown
        diff_cur = conn.execute(
            """
            SELECT 
                q.difficulty,
                COUNT(a.id) as attempts_count,
                SUM(CASE WHEN a.is_correct = 1 THEN 1 ELSE 0 END) as correct_count
            FROM attempts a
            JOIN questions q ON a.question_id = q.id
            WHERE a.subject_id = ?
            GROUP BY q.difficulty;
            """,
            (subject_id,)
        )
        difficulty_breakdown: Dict[str, Dict[str, Any]] = {}
        for dr in diff_cur.fetchall():
            d_name = dr["difficulty"]
            d_tot = int(dr["attempts_count"] or 0)
            d_corr = int(dr["correct_count"] or 0)
            difficulty_breakdown[d_name] = {
                "attempts_count": d_tot,
                "correct_count": d_corr,
                "accuracy_percent": round((d_corr / d_tot) * 100.0, 1) if d_tot > 0 else None
            }

        # Topic performance
        topics_perf = self.detector.analyze_topic_performance(subject_id=subject_id)

        return SubjectDetailedAnalytics(
            subject_id=subject_id,
            subject_name=subject_name,
            total_questions_attempted=total_q,
            total_submissions=total_sub,
            accepted_submissions=accepted,
            incorrect_submissions=incorrect,
            accuracy_percent=accuracy,
            compilation_syntax_errors=syntax_errs,
            runtime_errors=runtime_errs,
            repeated_mistakes_count=repeated_mistakes,
            unanswered_mcqs_count=unanswered,
            difficulty_breakdown=difficulty_breakdown,
            topics_performance=topics_perf
        )

    def get_overall_analytics(self) -> OverallAnalyticsResponse:
        """Computes comprehensive application learning analytics across all subjects."""
        conn = self.db.get_connection()

        # Total active study seconds
        cur_cols = conn.execute("PRAGMA table_info(study_sessions);")
        has_active_col = "active_duration_seconds" in {r[1] for r in cur_cols.fetchall()}

        if has_active_col:
            cur_sess = conn.execute(
                "SELECT SUM(active_duration_seconds), COUNT(*) FROM study_sessions WHERE status = 'completed';"
            )
        else:
            cur_sess = conn.execute(
                "SELECT SUM(duration_seconds), COUNT(*) FROM study_sessions WHERE ended_at IS NOT NULL;"
            )
        sess_row = cur_sess.fetchone()
        total_active_sec = int(sess_row[0] or 0)
        total_sessions = int(sess_row[1] or 0)
        total_hours = round(total_active_sec / 3600.0, 1)

        # Subject-specific metrics
        subjects_dict: Dict[str, SubjectDetailedAnalytics] = {}
        for s_id in ["ips", "webdev", "maths"]:
            subjects_dict[s_id] = self.get_subject_analytics(s_id)

        # Weekly study consistency (last 7 calendar days)
        now = datetime.now(timezone.utc)
        weekly_consistency: List[Dict[str, Any]] = []

        for i in range(6, -1, -1):
            day_dt = now - timedelta(days=i)
            day_str = day_dt.strftime("%Y-%m-%d")
            day_label = day_dt.strftime("%a %d")

            # Questions attempted on this date
            cur_day_q = conn.execute(
                "SELECT COUNT(*), SUM(CASE WHEN is_correct = 1 THEN 1 ELSE 0 END) "
                "FROM attempts WHERE attempted_at LIKE ?;",
                (f"{day_str}%",)
            )
            q_row = cur_day_q.fetchone()
            q_tot = int(q_row[0] or 0)
            q_corr = int(q_row[1] or 0)

            # Active study duration on this date
            if has_active_col:
                cur_day_s = conn.execute(
                    "SELECT SUM(active_duration_seconds) FROM study_sessions "
                    "WHERE started_at LIKE ? AND status = 'completed';",
                    (f"{day_str}%",)
                )
            else:
                cur_day_s = conn.execute(
                    "SELECT SUM(duration_seconds) FROM study_sessions WHERE started_at LIKE ?;",
                    (f"{day_str}%",)
                )
            dur_sec = int(cur_day_s.fetchone()[0] or 0)

            weekly_consistency.append({
                "date": day_str,
                "label": day_label,
                "questions_count": q_tot,
                "correct_count": q_corr,
                "active_duration_minutes": round(dur_sec / 60.0, 1)
            })

        # Accuracy trends (rolling 7 periods of 2 days over last 14 days)
        accuracy_trends: List[Dict[str, Any]] = []
        for i in range(12, -1, -2):
            period_start = (now - timedelta(days=i + 1)).strftime("%Y-%m-%d")
            period_end = (now - timedelta(days=i)).strftime("%Y-%m-%d")
            label = (now - timedelta(days=i)).strftime("%b %d")

            cur_trend = conn.execute(
                "SELECT COUNT(*), SUM(CASE WHEN is_correct = 1 THEN 1 ELSE 0 END) "
                "FROM attempts WHERE attempted_at >= ? AND attempted_at <= ?;",
                (f"{period_start}T00:00:00", f"{period_end}T23:59:59")
            )
            t_row = cur_trend.fetchone()
            t_tot = int(t_row[0] or 0)
            t_corr = int(t_row[1] or 0)

            accuracy_trends.append({
                "period": label,
                "total_attempts": t_tot,
                "accuracy_percent": round((t_corr / t_tot) * 100.0, 1) if t_tot > 0 else None
            })

        # Topics needing attention & insufficient data
        all_topics = self.detector.analyze_topic_performance()
        needing_attention = [t for t in all_topics if t.performance_band in ("critical_review", "needs_practice")]
        insufficient_data = [t for t in all_topics if t.performance_band == "insufficient_data"]

        return OverallAnalyticsResponse(
            total_active_study_seconds=total_active_sec,
            total_active_study_hours=total_hours,
            total_sessions_completed=total_sessions,
            weekly_consistency=weekly_consistency,
            accuracy_trends=accuracy_trends,
            subjects=subjects_dict,
            topics_needing_attention=needing_attention,
            insufficient_data_topics=insufficient_data
        )
