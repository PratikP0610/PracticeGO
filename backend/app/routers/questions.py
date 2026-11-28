import logging
from fastapi import APIRouter, HTTPException, Query, status
from app.database.connection import db
from app.database.repositories.questions import QuestionsRepository
from app.models.schemas import (
    QuestionBankCreate, QuestionBankResponse,
    QuestionCreate, QuestionResponse
)
from app.schemas.question_generation import (
    QuestionGenerationRequest,
    QuestionGenerationResponse,
    QuestionReviewRequest,
    QuestionReviewResponse,
    QuestionCancelRequest,
    QuestionCancelResponse
)
from app.services.cancellation import cancellation_manager
from app.services.idempotency import IdempotencyConflictError, IdempotencyParameterMismatchError
from app.services.question_generation import (
    QuestionGenerationService,
    QuestionGenerationError,
    UngroundedGenerationError,
    InsufficientApprovedSourceMaterialError,
    QuotaExceededError,
    SubjectConstraintError,
    QuestionValidationError,
    GenerationTimeoutError,
    ServiceUnavailableError,
    ProviderConfigurationError,
    GenerationCancelledError
)

logger = logging.getLogger("practicego.questions_api")

router = APIRouter(tags=["Questions & Banks"])

# =============================================================================
# Question Banks
# =============================================================================
@router.get("/question-banks", response_model=list[QuestionBankResponse])
def list_question_banks(subject_id: str | None = Query(None)):
    repo = QuestionsRepository(db)
    return repo.get_banks(subject_id=subject_id)

@router.post("/question-banks", response_model=QuestionBankResponse, status_code=status.HTTP_201_CREATED)
def create_question_bank(bank: QuestionBankCreate):
    repo = QuestionsRepository(db)
    return repo.create_bank(bank)

# =============================================================================
# Individual Questions
# =============================================================================
@router.get("/questions", response_model=list[QuestionResponse])
def list_questions(
    subject_id: str | None = Query(None),
    question_bank_id: str | None = Query(None),
    topic_id: str | None = Query(None),
    difficulty: str | None = Query(None),
    verification_status: str | None = Query(None),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0)
):
    repo = QuestionsRepository(db)
    return repo.get_questions(
        subject_id=subject_id,
        question_bank_id=question_bank_id,
        topic_id=topic_id,
        difficulty=difficulty,
        verification_status=verification_status,
        limit=limit,
        offset=offset
    )

@router.get("/questions/pending", response_model=list[QuestionResponse])
def list_pending_questions(
    subject_id: str | None = Query(None),
    question_bank_id: str | None = Query(None),
    topic_id: str | None = Query(None),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0)
):
    """Retrieves all pending-review questions persisted in SQLite across generation sessions."""
    repo = QuestionsRepository(db)
    return repo.get_questions(
        subject_id=subject_id,
        question_bank_id=question_bank_id,
        topic_id=topic_id,
        verification_status="pending_review",
        limit=limit,
        offset=offset
    )

@router.get("/questions/{question_id}", response_model=QuestionResponse)
def get_question(question_id: str):
    repo = QuestionsRepository(db)
    q = repo.get_by_id(question_id)
    if not q:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Question '{question_id}' not found."
        )
    return q

@router.post("/questions", response_model=QuestionResponse, status_code=status.HTTP_201_CREATED)
def create_question(question: QuestionCreate):
    repo = QuestionsRepository(db)
    if repo.get_by_id(question.id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Question with id '{question.id}' already exists."
        )
    return repo.create_question(question)

# =============================================================================
# Phase 4: Grounded AI Question Generation & Review
# =============================================================================
@router.post("/questions/generate", response_model=QuestionGenerationResponse, status_code=status.HTTP_201_CREATED)
def generate_questions(payload: QuestionGenerationRequest):
    """
    Phase 4: Grounded AI Question Generation Engine.
    - Grounds questions strictly in student-approved topics and effective material text.
    - Enforces subject-specific rules (IPS: Java, WebDev: JS, Maths: MCQ-only).
    - Quota-aware with free-tier limit enforcement and API usage logging.
    - Preserves topics.learning_status (not_started) strictly.
    - Cooperatively cancellable via client_request_id.
    - Idempotent via idempotency_key.
    """
    svc = QuestionGenerationService(database=db)
    try:
        return svc.generate_questions(payload)
    except IdempotencyConflictError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))
    except IdempotencyParameterMismatchError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))
    except GenerationCancelledError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except QuotaExceededError as e:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(e))
    except GenerationTimeoutError as e:
        raise HTTPException(status_code=status.HTTP_504_GATEWAY_TIMEOUT, detail=str(e))
    except ServiceUnavailableError as e:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(e))
    except ProviderConfigurationError as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"error_type": "provider_credential_error", "message": str(e)}
        )
    except InsufficientApprovedSourceMaterialError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))
    except (SubjectConstraintError, QuestionValidationError) as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))
    except UngroundedGenerationError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except QuestionGenerationError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except Exception as e:
        logger.error("Question generation failed: %s", e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to generate questions: {e}"
        )

@router.post("/questions/cancel", response_model=QuestionCancelResponse, status_code=status.HTTP_200_OK)
def cancel_generation(payload: QuestionCancelRequest):
    """
    Cooperatively cancels an in-progress question generation request.
    Stops subsequent sub-batches from executing and discards uncommitted questions.
    Already committed questions in SQLite are preserved honestly.
    """
    cancellation_manager.request_cancellation(payload.client_request_id)
    return QuestionCancelResponse(
        status="cancellation_requested",
        client_request_id=payload.client_request_id,
        message=f"Cancellation requested for {payload.client_request_id}."
    )

@router.patch("/questions/{question_id}/review", response_model=QuestionReviewResponse)
def review_question(question_id: str, payload: QuestionReviewRequest):
    """
    Phase 4: Student Question Review & Approval Endpoint.
    - Allows student to accept, edit, or reject generated questions.
    - Accepted questions transition verification_status to 'verified'.
    - STRICT INVARIANT: Does NOT mutate topics.learning_status.
    """
    svc = QuestionGenerationService(database=db)
    try:
        return svc.review_question(question_id, payload)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except Exception as e:
        logger.error("Question review failed: %s", e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to review question: {e}"
        )
