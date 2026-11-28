"""
Explainable Revision Scheduling Router (Phase 7).
Provides:
- Retrieval of scheduled and overdue revisions.
- Postponement of revisions (+N days).
- Dismissal of revisions.
- Marking revisions completed after successful review.
"""

from typing import List, Optional
from fastapi import APIRouter, HTTPException, Query, status

from app.database.connection import db
from app.models.schemas import RevisionItemResponse, RevisionPostponeRequest
from app.services.revision_scheduler import RevisionScheduler

router = APIRouter(prefix="/revision", tags=["Revision Scheduler"])


@router.get("/due", response_model=List[RevisionItemResponse])
def get_due_revisions(subject_id: Optional[str] = Query(None)):
    """Returns scheduled and overdue revisions."""
    scheduler = RevisionScheduler(database=db)
    return scheduler.get_due_revisions(subject_id=subject_id)


@router.post("/{item_id}/postpone", response_model=RevisionItemResponse)
def postpone_revision(item_id: str, req: RevisionPostponeRequest):
    """Postpones a scheduled revision by N days."""
    scheduler = RevisionScheduler(database=db)
    res = scheduler.postpone(item_id=item_id, days=req.days)
    if not res:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Revision item '{item_id}' not found.")
    return res


@router.post("/{item_id}/dismiss", response_model=RevisionItemResponse)
def dismiss_revision(item_id: str):
    """Dismisses a revision item."""
    scheduler = RevisionScheduler(database=db)
    res = scheduler.dismiss(item_id=item_id)
    if not res:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Revision item '{item_id}' not found.")
    return res


@router.post("/{item_id}/complete", response_model=RevisionItemResponse)
def complete_revision(item_id: str):
    """Marks a revision completed after a successful practice session."""
    scheduler = RevisionScheduler(database=db)
    res = scheduler.complete_successful_revision(item_id=item_id)
    if not res:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Revision item '{item_id}' not found.")
    return res

