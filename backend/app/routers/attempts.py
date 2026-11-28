from fastapi import APIRouter, HTTPException, Query, status
from app.database.connection import db
from app.database.repositories.attempts import AttemptsRepository
from app.models.schemas import AttemptCreate, AttemptResponse

router = APIRouter(prefix="/attempts", tags=["Attempts"])

@router.post("", response_model=AttemptResponse, status_code=status.HTTP_201_CREATED)
def record_attempt(attempt: AttemptCreate):
    repo = AttemptsRepository(db)
    return repo.record_attempt(attempt)

@router.get("/recent", response_model=list[AttemptResponse])
def get_recent_attempts(limit: int = Query(10, ge=1, le=50)):
    repo = AttemptsRepository(db)
    return repo.get_recent(limit=limit)

@router.get("/question/{question_id}", response_model=list[AttemptResponse])
def get_attempts_for_question(question_id: str):
    repo = AttemptsRepository(db)
    return repo.get_by_question(question_id)

@router.get("/stats")
def get_attempt_stats():
    repo = AttemptsRepository(db)
    return repo.get_aggregate_stats()

