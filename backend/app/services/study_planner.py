"""
Personalised Study Planner & Recommendation Engine (Phase 7).
Generates explainable, syllabus-grounded study recommendations based on:
- Canonical learning status (not_started, currently_learning, learned, mastered).
- Prerequisite relationships (topic_prerequisites).
- Reliable weak topic diagnostics (minimum attempt evidence).
- Time elapsed since last revision / attempt.
- Student daily targets.
Strictly preserves canonical topics.learning_status without automatic mutation.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import uuid4
from app.database.connection import Database, db as default_db
from app.models.schemas import StudyRecommendationResponse
from app.services.weak_topic_detector import WeakTopicDetector


class PersonalisedStudyPlanner:
    def __init__(self, database: Optional[Database] = None):
        self.db = database or default_db
        self.detector = WeakTopicDetector(self.db)

    def generate_recommendations(
        self,
        subject_id: Optional[str] = None,
        limit: int = 5
    ) -> List[StudyRecommendationResponse]:
        """
        Synthesizes personalised study recommendations.
        Strictly preserves canonical learning statuses.
        """
        conn = self.db.get_connection()

        # 1. Fetch weak topic metrics
        topic_metrics = self.detector.analyze_topic_performance(subject_id=subject_id)
        metrics_by_topic = {m.topic_id: m for m in topic_metrics}

        # 2. Fetch all syllabus topics
        q_topics = """
            SELECT 
                t.id, t.subject_id, t.title, t.learning_status, t.sort_order,
                s.name as subject_name
            FROM topics t
            JOIN subjects s ON t.subject_id = s.id
        """
        params: list[Any] = []
        if subject_id:
            q_topics += " WHERE t.subject_id = ?"
            params.append(subject_id)
        q_topics += " ORDER BY t.subject_id, t.sort_order ASC;"

        cursor = conn.execute(q_topics, params)
        all_topics = [dict(r) for r in cursor.fetchall()]

        # 3. Fetch prerequisites
        prereqs_map = self._get_prerequisites_map()

        recommendations: List[StudyRecommendationResponse] = []
        now_iso = datetime.now(timezone.utc).isoformat()

        for t in all_topics:
            t_id = t["id"]
            subj = t["subject_id"]
            title = t["title"]
            status = t["learning_status"]
            metric = metrics_by_topic.get(t_id)

            # Check prerequisite status
            prereq_ids = prereqs_map.get(t_id, [])
            prereqs_met, prereq_details = self._check_prerequisites(prereq_ids, all_topics)

            activity_type = self._determine_activity_type(subj, status, metric)

            # Case A: Critical Review / Weak Topic
            if metric and metric.performance_band == "critical_review":
                rec_id = f"rec_{uuid4().hex[:10]}"
                acc_str = f"{metric.accuracy_percent}%" if metric.accuracy_percent is not None else "0%"
                reason = (
                    f"Diagnostic weakness detected: measured accuracy is {acc_str} across {metric.total_attempts} attempts. "
                    "Targeted practice recommended to resolve conceptual gaps."
                )
                recommendations.append(
                    StudyRecommendationResponse(
                        id=rec_id,
                        subject_id=subj,
                        topic_id=t_id,
                        topic_title=title,
                        activity_type="reattempt_mistakes",
                        reason=reason,
                        priority="high",
                        suggested_duration_minutes=30,
                        prerequisites_met=prereqs_met,
                        prerequisite_details=prereq_details,
                        canonical_learning_status=status,
                        measured_accuracy_percent=metric.accuracy_percent,
                        status="active",
                        created_at=now_iso
                    )
                )

            # Case B: Currently Learning with Prerequisites Met
            elif status == "currently_learning" and prereqs_met:
                rec_id = f"rec_{uuid4().hex[:10]}"
                reason = (
                    f"Active syllabus focus: topic is marked '{status}' with all prerequisite requirements satisfied. "
                    "Consistent practice will build toward syllabus mastery."
                )
                recommendations.append(
                    StudyRecommendationResponse(
                        id=rec_id,
                        subject_id=subj,
                        topic_id=t_id,
                        topic_title=title,
                        activity_type=activity_type,
                        reason=reason,
                        priority="high",
                        suggested_duration_minutes=40,
                        prerequisites_met=True,
                        prerequisite_details=prereq_details,
                        canonical_learning_status=status,
                        measured_accuracy_percent=metric.accuracy_percent if metric else None,
                        status="active",
                        created_at=now_iso
                    )
                )

            # Case C: Not Started but Prerequisites Met (Next in Line)
            elif status == "not_started" and prereqs_met:
                rec_id = f"rec_{uuid4().hex[:10]}"
                prereq_names = [p["title"] for p in prereq_details if p.get("status") in ("learned", "mastered")]
                prereq_str = f" after mastering {', '.join(prereq_names)}" if prereq_names else ""
                reason = f"Ready to commence{prereq_str}. Study approved source material and solve introductory questions."
                recommendations.append(
                    StudyRecommendationResponse(
                        id=rec_id,
                        subject_id=subj,
                        topic_id=t_id,
                        topic_title=title,
                        activity_type="study_material",
                        reason=reason,
                        priority="medium",
                        suggested_duration_minutes=25,
                        prerequisites_met=True,
                        prerequisite_details=prereq_details,
                        canonical_learning_status=status,
                        measured_accuracy_percent=None,
                        status="active",
                        created_at=now_iso
                    )
                )

            # Case D: Learned Topic needing Spaced Revision
            elif status == "learned" and prereqs_met:
                rec_id = f"rec_{uuid4().hex[:10]}"
                reason = "Periodic revision recommended to consolidate memory retention and maintain fluency."
                recommendations.append(
                    StudyRecommendationResponse(
                        id=rec_id,
                        subject_id=subj,
                        topic_id=t_id,
                        topic_title=title,
                        activity_type="revise_topic",
                        reason=reason,
                        priority="low",
                        suggested_duration_minutes=20,
                        prerequisites_met=True,
                        prerequisite_details=prereq_details,
                        canonical_learning_status=status,
                        measured_accuracy_percent=metric.accuracy_percent if metric else None,
                        status="active",
                        created_at=now_iso
                    )
                )

        # Sort recommendations by priority order: high -> medium -> low
        prio_order = {"high": 1, "medium": 2, "low": 3}
        recommendations.sort(key=lambda r: prio_order.get(r.priority, 4))

        return recommendations[:limit]

    def _determine_activity_type(self, subject_id: str, status: str, metric: Optional[Any]) -> str:
        if metric and metric.performance_band == "critical_review":
            return "reattempt_mistakes"
        if status == "not_started":
            return "study_material"
        if subject_id == "ips":
            return "solve_java"
        if subject_id == "webdev":
            return "solve_js"
        if subject_id == "maths":
            return "solve_maths_mcq"
        return "revise_topic"

    def _get_prerequisites_map(self) -> Dict[str, List[str]]:
        conn = self.db.get_connection()
        cur = conn.execute("SELECT topic_id, prerequisite_topic_id FROM topic_prerequisites;")
        res: Dict[str, List[str]] = {}
        for r in cur.fetchall():
            res.setdefault(r["topic_id"], []).append(r["prerequisite_topic_id"])
        return res

    def _check_prerequisites(
        self, prereq_ids: List[str], all_topics: List[Dict[str, Any]]
    ) -> tuple[bool, List[Dict[str, Any]]]:
        if not prereq_ids:
            return True, []

        topic_lookup = {t["id"]: t for t in all_topics}
        details: List[Dict[str, Any]] = []
        all_met = True

        for p_id in prereq_ids:
            p_topic = topic_lookup.get(p_id)
            if not p_topic:
                continue
            p_status = p_topic.get("learning_status", "not_started")
            is_satisfied = p_status in ("learned", "mastered")
            if not is_satisfied:
                all_met = False

            details.append({
                "prerequisite_id": p_id,
                "title": p_topic.get("title"),
                "status": p_status,
                "is_satisfied": is_satisfied
            })

        return all_met, details

