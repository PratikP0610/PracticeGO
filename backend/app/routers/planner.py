"""
Personalised Study Planner & Daily Practice Routine Router (Phase 7).
Provides:
- Personalised syllabus-grounded study recommendations.
- Daily target configuration and routine task management.
"""

from datetime import datetime, timezone
from typing import List, Optional
from fastapi import APIRouter, Body, HTTPException, Query, status

from app.database.connection import db
from app.database.repositories.daily_targets import DailyTargetsRepository
from app.models.schemas import (
    DailyTargetConfigRequest,
    DailyTargetResponse,
    DailyTargetTaskResponse,
    RoutineTaskCreateRequest,
    RoutineTaskUpdateRequest,
    StudyRecommendationResponse,
)
from app.services.study_planner import PersonalisedStudyPlanner

router = APIRouter(prefix="/planner", tags=["Study Planner & Daily Routines"])


@router.get("/recommendations", response_model=List[StudyRecommendationResponse])
def get_study_recommendations(
    subject_id: Optional[str] = Query(None, description="Optional subject filter"),
    limit: int = Query(5, ge=1, le=50)
):
    """
    Returns personalized study recommendations based on student goals,
    canonical learning status, prerequisites, and verified weak topics.
    Does NOT mutate canonical learning status.
    """
    planner = PersonalisedStudyPlanner(database=db)
    return planner.generate_recommendations(subject_id=subject_id, limit=limit)


@router.get("/daily-routines", response_model=DailyTargetResponse)
def get_daily_routine(target_date: Optional[str] = Query(None)):
    """Retrieves planned vs completed tasks and daily targets for a date."""
    target_date = target_date or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    repo = DailyTargetsRepository(db)
    return repo.get_or_create_for_date(target_date)


@router.post("/daily-routines/configure", response_model=DailyTargetResponse)
def configure_daily_routine(req: DailyTargetConfigRequest):
    """Configures daily study targets (target count, duration, focus subjects)."""
    repo = DailyTargetsRepository(db)
    return repo.configure_target(req)


@router.post("/daily-routines/tasks", response_model=DailyTargetResponse, status_code=status.HTTP_201_CREATED)
def add_routine_task(req: RoutineTaskCreateRequest):
    """Adds a custom task to the daily routine."""
    target_date = req.target_date or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    repo = DailyTargetsRepository(db)
    return repo.add_task(
        target_date=target_date,
        title=req.title,
        subject_id=req.subject_id,
        topic_id=req.topic_id,
        activity_type=req.activity_type,
        target_count=req.target_count
    )


@router.patch("/daily-routines/tasks/{task_id}", response_model=DailyTargetTaskResponse)
@router.put("/daily-routines/tasks/{task_id}", response_model=DailyTargetTaskResponse)
def update_task_status(task_id: str, req: RoutineTaskUpdateRequest):
    """Updates completion status or count for a daily routine task."""
    repo = DailyTargetsRepository(db)
    if req.is_completed is not None:
        ok = repo.update_task_status(task_id, req.is_completed)
        if not ok:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Task '{task_id}' not found.")
    if req.completed_count is not None:
        repo.update_task_completed_count(task_id, req.completed_count)

    task = repo.get_task(task_id)
    if not task:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Task '{task_id}' not found.")
    return task
