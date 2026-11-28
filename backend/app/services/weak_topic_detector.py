"""
Reliable Weak Topic Detection Engine (Phase 7).
Enforces:
- Minimum attempt thresholds (prevents false diagnoses on 1-2 attempts).
- Clear separation between:
  1. Student-declared canonical learning status (topics.learning_status)
  2. Measured practice performance (insufficient_data, critical_review, needs_practice, proficient)
  3. Recommended revision priority (high, medium, low, none)
- Strict non-mutation of topics.learning_status.
"""

from typing import Any, Dict, List, Optional
from app.database.connection import Database, db as default_db
from app.models.schemas import TopicPerformanceMetric

MINIMUM_ATTEMPTS_THRESHOLD = 3


class WeakTopicDetector:
    def __init__(self, database: Optional[Database] = None):
        self.db = database or default_db

    def analyze_topic_performance(
        self,
        subject_id: Optional[str] = None,
        min_attempts: int = MINIMUM_ATTEMPTS_THRESHOLD
    ) -> List[TopicPerformanceMetric]:
        """
        Analyzes performance across all syllabus topics.
        Strictly preserves canonical topics.learning_status without mutation.
        """
        conn = self.db.get_connection()

        query = """
            SELECT 
                t.id as topic_id,
                t.title as topic_title,
                t.subject_id,
                t.learning_status as canonical_learning_status,
                COUNT(a.id) as total_attempts,
                SUM(CASE WHEN a.is_correct = 1 THEN 1 ELSE 0 END) as correct_attempts,
                SUM(CASE WHEN a.is_correct = 0 THEN 1 ELSE 0 END) as failed_attempts,
                MAX(a.attempted_at) as last_attempted_at
            FROM topics t
            LEFT JOIN questions q ON q.topic_id = t.id
            LEFT JOIN attempts a ON a.question_id = q.id
        """
        params: List[Any] = []
        if subject_id:
            query += " WHERE t.subject_id = ?"
            params.append(subject_id)

        query += """
            GROUP BY t.id, t.title, t.subject_id, t.learning_status
            ORDER BY t.subject_id, t.sort_order ASC;
        """

        cursor = conn.execute(query, params)
        rows = cursor.fetchall()

        results: List[TopicPerformanceMetric] = []

        for r in rows:
            t_id = r["topic_id"]
            tot = int(r["total_attempts"] or 0)
            corr = int(r["correct_attempts"] or 0)
            failed = int(r["failed_attempts"] or 0)
            canonical = r["canonical_learning_status"] or "not_started"
            last_attempt = r["last_attempted_at"]

            # Count recent errors in the last 5 attempts for this topic
            recent_errors = self._count_recent_errors(t_id, limit=5)

            # Determine performance band and recommended priority
            if tot < min_attempts:
                # INSUFFICIENT DATA: Do not label weak based on 1-2 attempts
                perf_band = "insufficient_data"
                accuracy = None
                rec_prio = "none"
            else:
                accuracy = round((corr / tot) * 100.0, 1)

                if accuracy < 50.0 or recent_errors >= 3:
                    perf_band = "critical_review"
                    rec_prio = "high"
                elif accuracy < 70.0 or recent_errors >= 2:
                    perf_band = "needs_practice"
                    rec_prio = "medium"
                else:
                    perf_band = "proficient"
                    rec_prio = "none" if canonical == "mastered" else "low"

            results.append(
                TopicPerformanceMetric(
                    topic_id=t_id,
                    topic_title=r["topic_title"],
                    subject_id=r["subject_id"],
                    canonical_learning_status=canonical,
                    total_attempts=tot,
                    correct_attempts=corr,
                    accuracy_percent=accuracy,
                    performance_band=perf_band,
                    recommended_priority=rec_prio,
                    recent_errors_count=recent_errors,
                    last_attempted_at=last_attempt
                )
            )

        return results

    def get_weak_topics(self, subject_id: Optional[str] = None) -> List[TopicPerformanceMetric]:
        """Returns only topics with verified performance evidence needing review."""
        all_metrics = self.analyze_topic_performance(subject_id=subject_id)
        return [
            m for m in all_metrics
            if m.performance_band in ("critical_review", "needs_practice")
        ]

    def _count_recent_errors(self, topic_id: str, limit: int = 5) -> int:
        conn = self.db.get_connection()
        query = """
            SELECT a.is_correct
            FROM attempts a
            JOIN questions q ON a.question_id = q.id
            WHERE q.topic_id = ?
            ORDER BY a.attempted_at DESC
            LIMIT ?;
        """
        cur = conn.execute(query, (topic_id, limit))
        rows = cur.fetchall()
        return sum(1 for r in rows if r["is_correct"] == 0)
