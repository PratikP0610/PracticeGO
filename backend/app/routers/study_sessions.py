"""
Study Sessions Router (Phase 7 Enhanced).
Provides lifecycle endpoints:
- Start session
- Pause session
- Resume session
- Complete session
- Abandon session
- Active session check
- Historical session listing
"""

import logging
from typing import List, Optional
from fastapi import APIRouter, HTTPException, Query, status

from app.database.connection import db
from app.database.repositories.study_sessions import StudySessionsRepository
from app.models.schemas import (
    StudySessionCompleteRequest,
    StudySessionCreate,
    StudySessionPauseRequest,
    StudySessionResponse,
    StudySessionResumeRequest,
    StudySessionStartRequest,
)

logger = logging.getLogger("practicego.sessions_api")

router = APIRouter(prefix="/study-sessions", tags=["Study Sessions"])


@router.post("/start", response_model=StudySessionResponse, status_code=status.HTTP_201_CREATED)
def start_study_session(req: StudySessionStartRequest):
    """Starts a new study session, setting status to active."""
    repo = StudySessionsRepository(db)
    return repo.start_session(req)


@router.post("/{session_id}/pause", response_model=StudySessionResponse)
def pause_study_session(session_id: str, req: StudySessionPauseRequest):
    """Pauses an active study session."""
    repo = StudySessionsRepository(db)
    res = repo.pause_session(session_id=session_id, active_duration_seconds=req.active_duration_seconds)
    if not res:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Session '{session_id}' not found.")
    return res


@router.post("/{session_id}/resume", response_model=StudySessionResponse)
def resume_study_session(session_id: str, req: StudySessionResumeRequest):
    """Resumes a paused study session."""
    repo = StudySessionsRepository(db)
    res = repo.resume_session(session_id=session_id, paused_duration_seconds=req.paused_duration_seconds)
    if not res:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Session '{session_id}' not found.")
    return res


@router.post("/{session_id}/complete", response_model=StudySessionResponse)
def complete_study_session(session_id: str, req: StudySessionCompleteRequest):
    """Completes a study session, persisting active duration and questions attempted/passed."""
    repo = StudySessionsRepository(db)
    res = repo.complete_session(session_id=session_id, req=req)
    if not res:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Session '{session_id}' not found.")
    return res


@router.post("/{session_id}/abandon", response_model=StudySessionResponse)
def abandon_study_session(session_id: str):
    """Abandons an active or paused study session."""
    repo = StudySessionsRepository(db)
    res = repo.abandon_session(session_id=session_id)
    if not res:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Session '{session_id}' not found.")
    return res


@router.get("/active", response_model=Optional[StudySessionResponse])
def get_active_session():
    """Returns the currently active or paused session, or null if none active."""
    repo = StudySessionsRepository(db)
    return repo.get_active_session()


@router.post("", response_model=StudySessionResponse, status_code=status.HTTP_201_CREATED)
def record_study_session(session: StudySessionCreate):
    """Records an already-finished study session (backward compatible)."""
    repo = StudySessionsRepository(db)
    return repo.record_session(session)


@router.get("/recent", response_model=List[StudySessionResponse])
def get_recent_sessions(
    limit: int = Query(10, ge=1, le=50),
    subject_id: Optional[str] = Query(None)
):
    repo = StudySessionsRepository(db)
    return repo.get_recent(limit=limit, subject_id=subject_id)


@router.get("/total-hours")
def get_total_study_hours():
    repo = StudySessionsRepository(db)
    return {
        "total_study_hours": repo.get_total_study_hours(),
        "total_active_seconds": repo.get_total_active_seconds()
    }
