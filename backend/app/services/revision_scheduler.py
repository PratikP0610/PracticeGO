"""
Explainable Revision Scheduler (Phase 7).
Schedules reviews based on:
- Failed attempts (queued for next-day review).
- Spaced review intervals (+1 day, +3 days, +7 days, +14 days).
- Missed session adaptation (reschedules overdue items smoothly).
Allows student to complete, postpone, or dismiss revisions.
"""

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from app.database.connection import Database, db as default_db
from app.database.repositories.revision_queue import RevisionQueueRepository
from app.models.schemas import RevisionItemResponse

INTERVAL_STEPS = [1, 3, 7, 14, 30]


class RevisionScheduler:
    def __init__(self, database: Optional[Database] = None):
        self.db = database or default_db
        self.repo = RevisionQueueRepository(self.db)

    def queue_failed_attempt(self, question_id: str, subject_id: str, error_detail: Optional[str] = None) -> dict[str, Any]:
        """Automatically queues a question with an explanation when an attempt fails."""
        explanation = f"Question attempted unsuccessfully. Review recommended to consolidate understanding: {error_detail or 'concept review'}"
        return self.repo.add_to_queue(
            question_id=question_id,
            subject_id=subject_id,
            reason="failed_attempt",
            explanation=explanation,
            interval_days=1,
            priority=2
        )

    def get_due_revisions(self, subject_id: Optional[str] = None) -> List[RevisionItemResponse]:
        """Returns pending revisions that are due or overdue, adapting to missed sessions."""
        rows = self.repo.get_pending_revisions(subject_id=subject_id)
        results: List[RevisionItemResponse] = []

        now_iso = datetime.now(timezone.utc).isoformat()

        for r in rows:
            sched = r.get("scheduled_for")
            is_overdue = bool(sched and sched <= now_iso)
            expl = r.get("explanation")
            if is_overdue and not expl:
                expl = "Scheduled revision session is due."

            results.append(
                RevisionItemResponse(
                    id=r["id"],
                    question_id=r["question_id"],
                    question_title=r.get("question_title", "Question"),
                    subject_id=r["subject_id"],
                    topic_id=r.get("topic_id"),
                    topic_title=r.get("topic_title"),
                    priority=r.get("priority", 1),
                    reason=r.get("reason", "failed_attempt"),
                    explanation=expl,
                    interval_days=r.get("interval_days", 1),
                    review_count=r.get("review_count", 0),
                    added_at=r["added_at"],
                    scheduled_for=sched,
                    postponed_until=r.get("postponed_until"),
                    status=r.get("status", "pending"),
                    is_resolved=bool(r.get("is_resolved", 0))
                )
            )
        return results

    def postpone(self, item_id: str, days: int = 1) -> Optional[RevisionItemResponse]:
        """Postpones a scheduled revision."""
        row = self.repo.postpone_revision(item_id=item_id, days=days)
        if not row:
            return None
        return self._to_response(row)

    def dismiss(self, item_id: str) -> Optional[RevisionItemResponse]:
        """Dismisses a revision item."""
        row = self.repo.dismiss_revision(item_id=item_id)
        if not row:
            return None
        return self._to_response(row)

    def complete_successful_revision(self, item_id: str) -> Optional[RevisionItemResponse]:
        """Advances the revision interval after successful completion."""
        row = self.repo.complete_revision(item_id=item_id)
        if not row:
            return None
        return self._to_response(row)

    def _to_response(self, r: dict[str, Any]) -> RevisionItemResponse:
        return RevisionItemResponse(
            id=r["id"],
            question_id=r["question_id"],
            question_title=r.get("question_title", "Question"),
            subject_id=r["subject_id"],
            topic_id=r.get("topic_id"),
            topic_title=r.get("topic_title"),
            priority=r.get("priority", 1),
            reason=r.get("reason", "failed_attempt"),
            explanation=r.get("explanation"),
            interval_days=r.get("interval_days", 1),
            review_count=r.get("review_count", 0),
            added_at=r["added_at"],
            scheduled_for=r.get("scheduled_for"),
            postponed_until=r.get("postponed_until"),
            status=r.get("status", "pending"),
            is_resolved=bool(r.get("is_resolved", 0))
        )

