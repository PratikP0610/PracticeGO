"""
Analytics & Learning Insights Router (Phase 7 Enhanced).
Provides:
- Multi-subject detailed analytics (Java, JS, Mathematics).
- Overall learning progress, weekly consistency, and accuracy trends.
- Reliable weak topic diagnostics with minimum evidence thresholds.
- Dashboard summary.
"""

from datetime import datetime, timezone
from typing import List, Optional
from fastapi import APIRouter, HTTPException, Query, status

from app.database.connection import db
from app.database.repositories.api_ledger import ApiLedgerRepository
from app.database.repositories.attempts import AttemptsRepository
from app.database.repositories.daily_targets import DailyTargetsRepository
from app.database.repositories.quotes import QuotesRepository
from app.database.repositories.study_sessions import StudySessionsRepository
from app.database.repositories.subjects import SubjectsRepository
from app.database.repositories.terms import TermsRepository
from app.models.schemas import (
    DashboardSummary,
    OverallAnalyticsResponse,
    SubjectDetailedAnalytics,
    TopicPerformanceMetric,
)
from app.services.analytics_service import AnalyticsService
from app.services.weak_topic_detector import WeakTopicDetector

router = APIRouter(prefix="/analytics", tags=["Analytics & Dashboard"])


@router.get("/dashboard", response_model=DashboardSummary)
def get_dashboard_summary():
    """Returns top-level dashboard summary metrics."""
    terms_repo = TermsRepository(db)
    subjects_repo = SubjectsRepository(db)
    targets_repo = DailyTargetsRepository(db)
    attempts_repo = AttemptsRepository(db)
    sessions_repo = StudySessionsRepository(db)
    quotes_repo = QuotesRepository(db)
    api_repo = ApiLedgerRepository(db)

    active_term = terms_repo.get_active()
    subjects = subjects_repo.get_all(term_id=active_term["id"] if active_term else None)

    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    daily_target = targets_repo.get_or_create_for_date(today_str)

    recent_attempts = attempts_repo.get_recent(limit=5)
    stats = attempts_repo.get_aggregate_stats()
    total_hours = sessions_repo.get_total_study_hours()
    quote = quotes_repo.get_next_quote()
    free_tier_status = api_repo.get_today_usage("gemini-3.8-flash")

    return DashboardSummary(
        active_term=active_term,  # type: ignore
        subjects=subjects,        # type: ignore
        daily_target=daily_target,# type: ignore
        recent_attempts=recent_attempts,  # type: ignore
        quote=quote,              # type: ignore
        total_questions_solved=stats["solved_questions"],
        overall_accuracy_percent=stats["accuracy_percent"],
        total_study_time_hours=total_hours,
        free_tier_status=free_tier_status
    )


@router.get("/overall", response_model=OverallAnalyticsResponse)
def get_overall_analytics():
    """Returns deep multi-subject learning analytics across all courses."""
    svc = AnalyticsService(database=db)
    return svc.get_overall_analytics()


@router.get("/subjects/{subject_id}", response_model=SubjectDetailedAnalytics)
def get_subject_analytics(subject_id: str):
    """Returns detailed performance analytics for a specific subject (ips, webdev, maths)."""
    valid_subjects = {"ips", "webdev", "maths"}
    if subject_id.lower() not in valid_subjects:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unknown subject '{subject_id}'. Must be one of: {sorted(list(valid_subjects))}"
        )
    svc = AnalyticsService(database=db)
    return svc.get_subject_analytics(subject_id.lower())


@router.get("/weak-topics", response_model=List[TopicPerformanceMetric])
def get_diagnosed_weak_topics(subject_id: Optional[str] = Query(None)):
    """Returns topics diagnosed with critical review or needs practice based on minimum attempt evidence."""
    detector = WeakTopicDetector(database=db)
    return detector.get_weak_topics(subject_id=subject_id)
