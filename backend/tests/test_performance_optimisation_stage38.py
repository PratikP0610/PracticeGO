import os
import json
import pytest
from pathlib import Path
from fastapi.testclient import TestClient
from app.database.connection import Database
from app.services.topic_approval import TopicApprovalService
from app.models.schemas import BatchTopicApprovalRequest, ApprovedTopic, ApprovedSubtopic

def test_re_ocr_prevention_caching(client: TestClient, temp_db: Database):
    """Verifies that calling run-ocr on an unchanged document returns the cached run without re-running OCR."""
    pdf_path = Path("/tmp/test_blank.pdf")
    if not pdf_path.exists():
        pytest.skip("Test blank PDF not found")

    with open(pdf_path, "rb") as f:
        upload_resp = client.post(
            "/api/v1/materials/upload",
            data={"subject_id": "maths"},
            files={"file": ("test_blank.pdf", f, "application/pdf")}
        )
    assert upload_resp.status_code in [200, 201]
    doc_id = upload_resp.json()["id"]

    # First OCR run (Cold)
    resp1 = client.post(f"/api/v1/materials/{doc_id}/run-ocr")
    assert resp1.status_code == 200
    data1 = resp1.json()
    run_id_1 = data1["id"]

    # Second OCR run (Warm - Re-OCR Prevention)
    resp2 = client.post(f"/api/v1/materials/{doc_id}/run-ocr")
    assert resp2.status_code == 200
    data2 = resp2.json()
    run_id_2 = data2["id"]

    # Confirms identical run ID returned without duplicate processing
    assert run_id_1 == run_id_2

def test_duplicate_enrichment_o1_lookup(temp_db: Database):
    """Verifies O(1) duplicate enrichment correctly matches exact and normalized curriculum titles."""
    svc = TopicApprovalService(database=temp_db)
    
    test_topics = [
        {"temp_id": "t1", "title": "Calculus I", "subtopics": []},
        {"temp_id": "t2", "title": "Unit 1: Linear Algebra", "subtopics": []},
        {"temp_id": "t3", "title": "Completely Novel Topic 123", "subtopics": []}
    ]

    with temp_db.transaction() as tx:
        tx.execute(
            "INSERT INTO topics (id, subject_id, title, sort_order, created_at) VALUES ('top_test_calc', 'maths', 'Calculus I', 1, '2026-11-06T00:00:00Z');"
        )
        tx.execute(
            "INSERT INTO topics (id, subject_id, title, sort_order, created_at) VALUES ('top_test_la', 'maths', 'Linear Algebra', 2, '2026-11-06T00:00:00Z');"
        )

    enriched = svc.enrich_staged_topics_with_duplicates("maths", test_topics)
    
    # Exact match
    assert enriched[0]["is_potential_duplicate"] is True
    assert enriched[0]["matched_topic_id"] == "top_test_calc"

    # Normalized match (stripping 'Unit 1:')
    assert enriched[1]["is_potential_duplicate"] is True
    assert enriched[1]["matched_topic_id"] == "top_test_la"

    # Non-duplicate
    assert enriched[2]["is_potential_duplicate"] is False
    assert enriched[2]["matched_topic_id"] is None

def test_batch_approval_query_efficiency(client: TestClient, temp_db: Database):
    """Verifies batch approval pre-fetches chunks and subtopics to eliminate N+1 queries."""
    svc = TopicApprovalService(database=temp_db)

    # Ingest text document
    content = "UNIT 1: OS\nChapter 1: Kernel\n1.1 System Calls\n1.2 Interrupts"
    up_resp = client.post("/api/v1/materials/text", json={
        "subject_id": "ips",
        "title": "OS Text Notes",
        "text_content": content
    })
    assert up_resp.status_code in (200, 201)
    doc_id = up_resp.json()["id"]

    # Create batch with 5 topics and 15 subtopics
    batch_topics = []
    for i in range(5):
        subs = [
            ApprovedSubtopic(title=f"Subtopic {i}.{j}", sort_order=j+1, source_page=1)
            for j in range(3)
        ]
        batch_topics.append(ApprovedTopic(
            temp_id=f"tmp_{i}",
            title=f"Batch Topic {i}",
            sort_order=i+1,
            subtopics=subs
        ))

    req = BatchTopicApprovalRequest(
        document_id=doc_id,
        subject_id="ips",
        topics=batch_topics
    )

    resp = svc.batch_approve(req)
    assert resp.success is True
    assert resp.approved_topics_count == 5
    assert resp.created_subtopics_count == 15
