import pytest
from fastapi.testclient import TestClient
from app.database.connection import Database
from app.models.schemas import (
    BatchTopicApprovalRequest,
    ApprovedTopic,
    ApprovedSubtopic
)
from app.services.topic_approval import TopicApprovalService

def create_sample_doc(client: TestClient, subject_id: str = "ips", title: str = "OS Basics") -> str:
    """Helper to ingest a text syllabus material and return its document_id."""
    content = f"""
    UNIT 1: KERNEL & MEMORY
    Chapter 1: Virtual Memory Management
    1.1 Paging and Segmentation
    - Page tables
    - TLB caching
    """
    res = client.post("/api/v1/materials/text", json={
        "subject_id": subject_id,
        "title": title,
        "text_content": content
    })
    assert res.status_code in (200, 201)
    return res.json()["id"]

def test_empty_batch_rejected_by_api_with_422(client: TestClient, temp_db: Database):
    """Verifies that submitting an empty topics list to the API endpoint is rejected with HTTP 422."""
    doc_id = create_sample_doc(client, "ips", "Empty Batch Test Doc")

    payload = {
        "document_id": doc_id,
        "subject_id": "ips",
        "topics": [],
        "rejected_temp_ids": []
    }

    res = client.post("/api/v1/topics/batch-approve", json=payload)
    assert res.status_code == 422
    data = res.json()
    assert "detail" in data
    # Verify the detail mentions validation on topics
    assert any("topics" in str(err) for err in data["detail"])

def test_empty_batch_rejected_by_service_layer_independently(temp_db: Database):
    """Verifies that TopicApprovalService independently rejects empty batches with ValueError."""
    # Ensure document exists in temp_db
    conn = temp_db.get_connection()
    doc_id = "doc_test_empty_service"
    conn.execute(
        """
        INSERT INTO documents (id, subject_id, filename, file_path, file_size_bytes, mime_type, page_count, created_at)
        VALUES (?, 'ips', 'test.pdf', '/tmp/test.pdf', 1000, 'application/pdf', 1, '2026-11-04T00:00:00Z');
        """,
        (doc_id,)
    )

    service = TopicApprovalService(database=temp_db)

    # Construct request with empty topics list
    req = BatchTopicApprovalRequest.model_construct(
        document_id=doc_id,
        subject_id="ips",
        topics=[],
        rejected_temp_ids=[]
    )

    with pytest.raises(ValueError) as excinfo:
        service.batch_approve(req)

    assert "must contain at least one topic" in str(excinfo.value)

def test_empty_batch_leaves_zero_database_mutations(client: TestClient, temp_db: Database):
    """Verifies that an attempted empty approval leaves no partial records in the database."""
    doc_id = create_sample_doc(client, "ips", "Integrity Test Doc")

    conn = temp_db.get_connection()
    topics_before = conn.execute("SELECT COUNT(*) FROM topics;").fetchone()[0]
    subtopics_before = conn.execute("SELECT COUNT(*) FROM subtopics;").fetchone()[0]
    dtl_before = conn.execute("SELECT COUNT(*) FROM document_topic_links;").fetchone()[0]

    # Attempt empty approval
    res = client.post("/api/v1/topics/batch-approve", json={
        "document_id": doc_id,
        "subject_id": "ips",
        "topics": []
    })
    assert res.status_code == 422

    # Verify zero mutations
    topics_after = conn.execute("SELECT COUNT(*) FROM topics;").fetchone()[0]
    subtopics_after = conn.execute("SELECT COUNT(*) FROM subtopics;").fetchone()[0]
    dtl_after = conn.execute("SELECT COUNT(*) FROM document_topic_links;").fetchone()[0]

    assert topics_after == topics_before
    assert subtopics_after == subtopics_before
    assert dtl_after == dtl_before

def test_valid_batch_approval_succeeds_with_count(client: TestClient, temp_db: Database):
    """Verifies that a valid, non-empty batch continues to succeed and returns approved_topics_count > 0."""
    doc_id = create_sample_doc(client, "ips", "Valid Batch Doc")

    payload = {
        "document_id": doc_id,
        "subject_id": "ips",
        "topics": [
            {
                "temp_id": "top_valid_1",
                "title": "Virtual Memory & Paging",
                "unit_title": "UNIT 1: KERNEL & MEMORY",
                "chapter_title": "Chapter 1: Virtual Memory Management",
                "description": "Virtual address translation using page tables.",
                "learning_status": "not_started",
                "sort_order": 1,
                "explicit_prerequisites": [],
                "subtopics": [
                    {
                        "title": "Page Table Walk",
                        "raw_text": "- Multi-level page tables",
                        "source_page": 1,
                        "source_chunk_id": f"chk_{doc_id}_1",
                        "sort_order": 1
                    }
                ],
                "source_pages": [1],
                "source_chunk_ids": [f"chk_{doc_id}_1"],
                "source_snippet": "Paging and Segmentation",
                "unit_source_page": 1,
                "unit_source_chunk_id": f"chk_{doc_id}_1",
                "unit_source_snippet": "UNIT 1: KERNEL & MEMORY",
                "chapter_source_page": 1,
                "chapter_source_chunk_id": f"chk_{doc_id}_1",
                "chapter_source_snippet": "Chapter 1: Virtual Memory Management",
                "confidence_score": 1.0
            }
        ],
        "rejected_temp_ids": []
    }

    res = client.post("/api/v1/topics/batch-approve", json=payload)
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    assert data["approved_topics_count"] == 1
    assert data["created_topics_count"] == 1
    assert data["created_subtopics_count"] == 1
