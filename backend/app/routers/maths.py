"""
FastAPI Router for Phase 6 Mathematics MCQ Engine.
Exposes endpoints for:
- Retrieving approved Mathematics MCQs.
- Evaluating single MCQ responses (immediate feedback).
- Submitting single attempts and persisting them to the attempts table.
- Submitting full practice sessions with weak-topic diagnostics.
- Retrieving past attempts for a question.
- Reporting weak topics without mutating canonical learning status.
"""

import logging
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, HTTPException, Query, status

from app.database.connection import db
from app.database.repositories.attempts import AttemptsRepository
from app.models.schemas import AttemptResponse
from app.services.maths.engine import (
    InvalidMCQStructureError,
    MathsMCQService,
    QuestionNotApprovedError,
    QuestionNotFoundError,
)
from app.services.maths.models import (
    MathsEvaluateRequest,
    MathsEvaluateResponse,
    MathsPracticeQuestion,
    MathsSessionSubmitRequest,
    MathsSessionSubmitResponse,
    MathsWeakTopicReport,
)

logger = logging.getLogger("practicego.maths_api")

router = APIRouter(prefix="/practice/maths", tags=["Mathematics MCQ Engine"])


@router.get("/questions", response_model=List[MathsPracticeQuestion])
def list_maths_questions(
    topic_id: Optional[str] = Query(None, description="Optional topic filter"),
    subtopic_id: Optional[str] = Query(None, description="Optional subtopic filter"),
    difficulty: Optional[str] = Query(None, description="Optional difficulty: 'beginner', 'intermediate', 'advanced', 'all'")
):
    """
    Retrieves approved Mathematics MCQs for practice sessions.
    Strictly excludes pending_review and flagged questions.
    Ensures every question has exactly 4 distinct options.
    """
    svc = MathsMCQService(database=db)
    try:
        return svc.get_practice_questions(
            topic_id=topic_id,
            subtopic_id=subtopic_id,
            difficulty=difficulty
        )
    except Exception as e:
        logger.error("Failed to list maths questions: %s", e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to retrieve mathematics questions: {str(e)}"
        )


@router.get("/questions/{question_id}", response_model=Dict[str, Any])
def get_maths_question(question_id: str):
    """
    Retrieves a single Mathematics MCQ by ID.
    """
    svc = MathsMCQService(database=db)
    try:
        return svc.get_question_by_id(question_id)
    except QuestionNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except QuestionNotApprovedError as e:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))
    except InvalidMCQStructureError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))


@router.post("/evaluate", response_model=MathsEvaluateResponse)
def evaluate_maths_answer(req: MathsEvaluateRequest):
    """
    Evaluates a single question answer without necessarily recording a final attempt
    (or records an attempt if persist_attempt is True).
    Returns deterministic verification steps and distractor analysis.
    """
    svc = MathsMCQService(database=db)
    try:
        return svc.evaluate_answer(req)
    except QuestionNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except QuestionNotApprovedError as e:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))
    except InvalidMCQStructureError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))
    except Exception as e:
        logger.error("Evaluation error: %s", e, exc_info=True)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Evaluation failed: {str(e)}")


@router.post("/submit", response_model=MathsEvaluateResponse, status_code=status.HTTP_201_CREATED)
def submit_maths_attempt(req: MathsEvaluateRequest):
    """
    Submits a final answer for a Mathematics question and records an immutable attempt.
    Guarantees topics.learning_status remains strictly unchanged.
    """
    svc = MathsMCQService(database=db)
    # Force persist_attempt to True for submission
    req.persist_attempt = True
    try:
        return svc.evaluate_answer(req)
    except QuestionNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except QuestionNotApprovedError as e:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))
    except InvalidMCQStructureError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))
    except Exception as e:
        logger.error("Submit error: %s", e, exc_info=True)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Submission failed: {str(e)}")


@router.post("/submit-session", response_model=MathsSessionSubmitResponse, status_code=status.HTTP_201_CREATED)
def submit_maths_session(req: MathsSessionSubmitRequest):
    """
    Submits an entire practice session of questions.
    Persists attempts for all questions and returns comprehensive session statistics
    with weak-topic diagnoses.
    """
    svc = MathsMCQService(database=db)
    try:
        return svc.submit_session(req)
    except Exception as e:
        logger.error("Session submit error: %s", e, exc_info=True)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Session submit failed: {str(e)}")


@router.get("/weak-topics", response_model=List[MathsWeakTopicReport])
def get_maths_weak_topics():
    """
    Analyzes student practice history across topics to identify weak areas.
    Preserves topics.learning_status strictly.
    """
    svc = MathsMCQService(database=db)
    try:
        return svc.get_weak_topics()
    except Exception as e:
        logger.error("Weak topics query error: %s", e, exc_info=True)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Query failed: {str(e)}")


@router.get("/questions/{question_id}/attempts", response_model=List[AttemptResponse])
def get_maths_question_attempts(question_id: str):
    """
    Retrieves previous practice attempts for a Mathematics question.
    """
    repo = AttemptsRepository(db)
    return repo.get_by_question(question_id)

