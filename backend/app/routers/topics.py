from fastapi import APIRouter, HTTPException, Query, Request, status
from pydantic import BaseModel
import logging
from app.database.connection import db
from app.database.repositories.topics import TopicsRepository
from app.models.schemas import (
    TopicCreate,
    TopicResponse,
    BatchTopicApprovalRequest,
    BatchTopicApprovalResponse,
    TopicProvenanceResponse
)
from app.services.topic_approval import TopicApprovalService, topic_approval_service

logger = logging.getLogger("practicego.topics_api")

router = APIRouter(prefix="/topics", tags=["Topics"])

class TopicStatusUpdate(BaseModel):
    learning_status: str

@router.get("", response_model=list[TopicResponse])
def list_topics_by_subject(subject_id: str = Query(..., description="Subject identifier")):
    repo = TopicsRepository(db)
    return repo.get_by_subject(subject_id)

@router.post("/batch-approve", response_model=BatchTopicApprovalResponse)
def batch_approve_topics(payload: BatchTopicApprovalRequest, request: Request):
    """
    Atomically persists an approved batch of staged topics, subtopics, and provenance links.
    - Preserves all 4 levels: Unit -> Chapter -> Topic -> Subtopic
    - Commits the whole batch in one transaction; rolls back completely on any failure
    - Enforces duplicate & re-approval protection without altering active learning records
    - Preserves canonical first-valid source citations with COALESCE
    """
    client_ip = request.client.host if request.client else "unknown"
    try:
        service = TopicApprovalService(database=db)
        result = service.batch_approve(payload)
        logger.info(
            "AUDIT: Topic batch approved by %s: %d topics, %d subtopics (subject=%s, doc=%s)",
            client_ip,
            result.approved_topics_count,
            result.created_subtopics_count + result.reused_subtopics_count,
            payload.subject_id,
            payload.document_id
        )
        return result
    except ValueError as e:
        msg = str(e)
        logger.warning("Validation error during batch approval: %s", msg)
        if "at least one topic" in msg:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=msg)
        if "not exist" in msg:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=msg)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=msg)
    except Exception as e:
        logger.error("Failed to batch-approve topics: %s", e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"An error occurred while persisting approved topics: {e}"
        )

@router.get("/{topic_id}", response_model=TopicResponse)
def get_topic(topic_id: str):
    repo = TopicsRepository(db)
    topic = repo.get_by_id(topic_id)
    if not topic:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Topic '{topic_id}' not found."
        )
    return topic

@router.get("/{topic_id}/provenance", response_model=TopicProvenanceResponse)
def get_topic_provenance(topic_id: str):
    """
    Retrieves complete four-level source provenance for a topic and its subtopics.
    """
    service = TopicApprovalService(database=db)
    prov = service.get_topic_provenance(topic_id)
    if not prov:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Topic '{topic_id}' not found or has no provenance records."
        )
    return prov

@router.post("", response_model=TopicResponse, status_code=status.HTTP_201_CREATED)
def create_topic(topic: TopicCreate):
    repo = TopicsRepository(db)
    if repo.get_by_id(topic.id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Topic with id '{topic.id}' already exists."
        )
    return repo.create(topic)

@router.patch("/{topic_id}/status", response_model=TopicResponse)
def update_topic_status(topic_id: str, update: TopicStatusUpdate):
    if update.learning_status not in ("not_started", "currently_learning", "learned", "mastered"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid learning status '{update.learning_status}'."
        )
    repo = TopicsRepository(db)
    updated = repo.update_status(topic_id, update.learning_status)
    if not updated:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Topic '{topic_id}' not found."
        )
    return updated

