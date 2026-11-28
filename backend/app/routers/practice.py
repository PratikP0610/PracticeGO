"""
FastAPI Router for Practice Workspaces and Isolated Code Execution.
"""

import logging
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, HTTPException, Query, status

from app.database.connection import db
from app.database.repositories.attempts import AttemptsRepository
from app.models.schemas import AttemptResponse
from app.services.sandbox.models import (
    EvaluationReport,
    PracticeExecutionRequest,
    PracticeSubmissionRequest,
    PracticeSubmissionResponse,
)
from app.services.sandbox.service import (
    CodeExecutionService,
    QuestionNotApprovedError,
    UnsupportedLanguageError,
)

logger = logging.getLogger("practicego.practice_api")

router = APIRouter(prefix="/practice", tags=["Practice Workspaces & Code Execution"])


@router.get("/questions", response_model=List[Dict[str, Any]])
def list_practice_questions(
    subject_id: str = Query(..., description="Subject code: 'ips', 'webdev', or 'maths'"),
    topic_id: Optional[str] = Query(None, description="Optional topic filter"),
    difficulty: Optional[str] = Query(None, description="Optional difficulty filter")
):
    """
    Retrieves approved questions for practice sessions.
    Strictly excludes pending_review and rejected questions.
    For coding (ips, webdev), masks inputs and expected outputs of hidden test cases.
    For mathematics, retrieves 4-option MCQs.
    """
    if subject_id == "maths":
        from app.services.maths.engine import MathsMCQService
        maths_svc = MathsMCQService(database=db)
        questions = maths_svc.get_practice_questions(topic_id=topic_id, difficulty=difficulty)
        return [q.model_dump() for q in questions]

    svc = CodeExecutionService(database=db)
    return svc.get_practice_questions(
        subject_id=subject_id,
        topic_id=topic_id,
        difficulty=difficulty
    )


@router.get("/questions/{question_id}", response_model=Dict[str, Any])
def get_practice_question(question_id: str):
    """
    Retrieves a single question for practice.
    """
    svc = CodeExecutionService(database=db)
    try:
        return svc.get_practice_question_by_id(question_id)
    except KeyError:
        try:
            from app.services.maths.engine import MathsMCQService
            return MathsMCQService(database=db).get_question_by_id(question_id)
        except Exception:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Question '{question_id}' not found."
            )
    except QuestionNotApprovedError as e:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(e)
        )


@router.post("/execute", response_model=EvaluationReport)
def execute_test_run(req: PracticeExecutionRequest):
    """
    Runs student code against visible test cases and custom test cases in the sandbox.
    Does NOT record an official attempt.
    """
    svc = CodeExecutionService(database=db)
    try:
        return svc.execute_test_run(req)
    except KeyError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except UnsupportedLanguageError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except Exception as e:
        logger.error("Test run execution failed: %s", e, exc_info=True)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Execution failed: {str(e)}")


@router.post("/submit", response_model=PracticeSubmissionResponse, status_code=status.HTTP_201_CREATED)
def submit_solution(req: PracticeSubmissionRequest):
    """
    Runs student code against ALL test cases (visible and hidden) in the sandbox,
    evaluates final score, and persists attempt to SQLite.
    Guarantees topics.learning_status remains strictly unchanged.
    """
    svc = CodeExecutionService(database=db)
    try:
        return svc.submit_solution(req)
    except KeyError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except UnsupportedLanguageError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except Exception as e:
        logger.error("Submission execution failed: %s", e, exc_info=True)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Submission failed: {str(e)}")


@router.get("/questions/{question_id}/attempts", response_model=List[AttemptResponse])
def get_question_attempts(question_id: str):
    """
    Retrieves previous practice attempts for a question.
    """
    repo = AttemptsRepository(db)
    return repo.get_by_question(question_id)

