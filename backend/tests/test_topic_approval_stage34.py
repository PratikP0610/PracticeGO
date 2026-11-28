import json
import pytest
from unittest.mock import patch
from fastapi.testclient import TestClient
from app.database.connection import Database
from app.models.schemas import (
    BatchTopicApprovalRequest,
    ApprovedTopic,
    ApprovedSubtopic
)

def create_test_doc(client: TestClient, subject_id: str = "ips", title: str = "Test Syllabus") -> str:
    """Helper to ingest a text syllabus material and return its document_id."""
    content = f"""
    // Document: {title}
    UNIT 1: HARDWARE & OS
    Chapter 1: Process Management
    1.1 Process Lifecycle
    - PCB structure
    - State transitions
    1.2 Process Scheduling
    - Round Robin
    - Priority Scheduling
    """
    res = client.post("/api/v1/materials/text", json={
        "subject_id": subject_id,
        "title": title,
        "text_content": content
    })
    assert res.status_code in (200, 201)
    return res.json()["id"]

def test_batch_approve_basic_success(client: TestClient, temp_db: Database):
    """Verifies that an approved batch of topics and subtopics persists atomically."""
    doc_id = create_test_doc(client, "ips", "OS Fundamentals")

    payload = {
        "document_id": doc_id,
        "subject_id": "ips",
        "topics": [
            {
                "temp_id": "staged_1",
                "title": "Process Lifecycle & State Machine",
                "unit_title": "UNIT 1: HARDWARE & OS",
                "chapter_title": "Chapter 1: Process Management",
                "description": "Lifecycle states from new to terminated.",
                "learning_status": "not_started",
                "sort_order": 10,
                "explicit_prerequisites": [],
                "subtopics": [
                    {
                        "title": "PCB structure",
                        "raw_text": "- PCB structure",
                        "source_page": 1,
                        "source_chunk_id": f"chk_{doc_id}_1",
                        "sort_order": 1
                    },
                    {
                        "title": "State transitions",
                        "raw_text": "- State transitions",
                        "source_page": 1,
                        "source_chunk_id": f"chk_{doc_id}_1",
                        "sort_order": 2
                    }
                ],
                "source_pages": [1],
                "source_chunk_ids": [f"chk_{doc_id}_1"],
                "source_snippet": "1.1 Process Lifecycle",
                "unit_source_page": 1,
                "unit_source_chunk_id": f"chk_{doc_id}_1",
                "unit_source_snippet": "UNIT 1: HARDWARE & OS",
                "chapter_source_page": 1,
                "chapter_source_chunk_id": f"chk_{doc_id}_1",
                "chapter_source_snippet": "Chapter 1: Process Management",
                "confidence_score": 0.95
            }
        ],
        "rejected_temp_ids": []
    }

    res = client.post("/api/v1/topics/batch-approve", json=payload)
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["success"] is True
    assert data["approved_topics_count"] == 1
    assert data["created_topics_count"] == 1
    assert data["created_subtopics_count"] == 2
    assert len(data["saved_topic_ids"]) == 1

    saved_id = data["saved_topic_ids"][0]
    # Verify topic in DB
    conn = temp_db.get_connection()
    t_row = conn.execute("SELECT * FROM topics WHERE id = ?;", (saved_id,)).fetchone()
    assert t_row is not None
    assert t_row["title"] == "Process Lifecycle & State Machine"
    assert t_row["unit_title"] == "UNIT 1: HARDWARE & OS"
    assert t_row["chapter_title"] == "Chapter 1: Process Management"
    assert t_row["learning_status"] == "not_started"

    # Verify subtopics in DB
    sub_rows = conn.execute("SELECT * FROM subtopics WHERE topic_id = ? ORDER BY sort_order ASC;", (saved_id,)).fetchall()
    assert len(sub_rows) == 2
    assert sub_rows[0]["title"] == "PCB structure"
    assert sub_rows[1]["title"] == "State transitions"

    # Verify document_topic_links
    link_row = conn.execute(
        "SELECT * FROM document_topic_links WHERE document_id = ? AND topic_id = ?;",
        (doc_id, saved_id)
    ).fetchone()
    assert link_row is not None
    assert link_row["unit_source_snippet"] == "UNIT 1: HARDWARE & OS"
    assert link_row["chapter_source_snippet"] == "Chapter 1: Process Management"

def test_batch_approve_partial_approval_and_rejection(client: TestClient, temp_db: Database):
    """Verifies that unselected/rejected staged topics are omitted from database mutation."""
    doc_id = create_test_doc(client, "ips", "Rejection Test")

    payload = {
        "document_id": doc_id,
        "subject_id": "ips",
        "topics": [
            {
                "temp_id": "top_keep",
                "title": "Approved Topic Only",
                "subtopics": []
            }
        ],
        "rejected_temp_ids": ["top_discard_1", "top_discard_2"]
    }

    res = client.post("/api/v1/topics/batch-approve", json=payload)
    assert res.status_code == 200
    data = res.json()
    assert data["approved_topics_count"] == 1
    assert data["rejected_topics_count"] == 2

    conn = temp_db.get_connection()
    # Ensure discarded topics were not inserted
    assert conn.execute("SELECT COUNT(*) FROM topics WHERE title LIKE '%discard%';").fetchone()[0] == 0

def test_batch_approve_topic_and_subtopic_editing(client: TestClient, temp_db: Database):
    """Verifies student can edit titles and descriptions before approving."""
    doc_id = create_test_doc(client, "ips", "Editing Test")

    payload = {
        "document_id": doc_id,
        "subject_id": "ips",
        "topics": [
            {
                "temp_id": "edit_1",
                "title": "Student Edited Title for CPU Scheduling",
                "description": "Student custom notes on multilevel feedback queues.",
                "subtopics": [
                    {
                        "title": "Edited Subtopic: MLFQ Details",
                        "raw_text": "- Original raw text"
                    }
                ]
            }
        ]
    }

    res = client.post("/api/v1/topics/batch-approve", json=payload)
    assert res.status_code == 200
    saved_id = res.json()["saved_topic_ids"][0]

    conn = temp_db.get_connection()
    t = conn.execute("SELECT * FROM topics WHERE id = ?;", (saved_id,)).fetchone()
    assert t["title"] == "Student Edited Title for CPU Scheduling"
    assert t["description"] == "Student custom notes on multilevel feedback queues."

    sub = conn.execute("SELECT * FROM subtopics WHERE topic_id = ?;", (saved_id,)).fetchone()
    assert sub["title"] == "Edited Subtopic: MLFQ Details"

def test_batch_approve_four_level_hierarchy_persistence(client: TestClient, temp_db: Database):
    """Verifies that Unit -> Chapter -> Topic -> Subtopic are independently stored and queryable."""
    doc_id = create_test_doc(client, "ips", "4-Level Syllabus")

    payload = {
        "document_id": doc_id,
        "subject_id": "ips",
        "topics": [
            {
                "title": "3.1 Cache Memory",
                "unit_title": "Unit 2: Storage & Caching",
                "chapter_title": "Chapter 3: Memory Organization",
                "subtopics": [
                    {"title": "Direct-Mapped Cache"},
                    {"title": "Set-Associative Cache"}
                ]
            }
        ]
    }

    res = client.post("/api/v1/topics/batch-approve", json=payload)
    assert res.status_code == 200

    # Query through the list API
    get_res = client.get("/api/v1/topics?subject_id=ips")
    assert get_res.status_code == 200
    topics = get_res.json()
    cache_top = next((t for t in topics if t["title"] == "3.1 Cache Memory"), None)
    assert cache_top is not None
    assert cache_top["unit_title"] == "Unit 2: Storage & Caching"
    assert cache_top["chapter_title"] == "Chapter 3: Memory Organization"
    assert len(cache_top["subtopics"]) == 2

def test_provenance_persistence_and_retrieval(client: TestClient, temp_db: Database):
    """Verifies that complete four-level source provenance is persisted and retrievable."""
    doc_id = create_test_doc(client, "ips", "Provenance Document")

    payload = {
        "document_id": doc_id,
        "subject_id": "ips",
        "topics": [
            {
                "title": "Virtual Memory Paging",
                "unit_title": "Unit 3: Operating Systems",
                "chapter_title": "Chapter 5: Virtual Memory",
                "source_pages": [4, 5],
                "source_chunk_ids": [f"chk_{doc_id}_1"],
                "source_snippet": "5.2 Virtual Memory Paging",
                "unit_source_page": 3,
                "unit_source_chunk_id": f"chk_{doc_id}_1",
                "unit_source_snippet": "Unit 3: Operating Systems",
                "chapter_source_page": 4,
                "chapter_source_chunk_id": f"chk_{doc_id}_1",
                "chapter_source_snippet": "Chapter 5: Virtual Memory",
                "subtopics": [
                    {
                        "title": "TLB misses",
                        "raw_text": "- TLB misses and hardware page table walks",
                        "source_page": 5,
                        "source_chunk_id": f"chk_{doc_id}_1"
                    }
                ]
            }
        ]
    }

    res = client.post("/api/v1/topics/batch-approve", json=payload)
    assert res.status_code == 200
    topic_id = res.json()["saved_topic_ids"][0]

    prov_res = client.get(f"/api/v1/topics/{topic_id}/provenance")
    assert prov_res.status_code == 200
    prov = prov_res.json()
    assert prov["topic_id"] == topic_id
    assert prov["unit_title"] == "Unit 3: Operating Systems"
    assert prov["chapter_title"] == "Chapter 5: Virtual Memory"

    # Verify document provenance
    assert len(prov["documents"]) == 1
    doc_prov = prov["documents"][0]
    assert doc_prov["document_id"] == doc_id
    assert doc_prov["source_pages"] == [4, 5]
    assert doc_prov["unit_source_page"] == 3
    assert doc_prov["unit_source_snippet"] == "Unit 3: Operating Systems"
    assert doc_prov["chapter_source_page"] == 4
    assert doc_prov["chapter_source_snippet"] == "Chapter 5: Virtual Memory"

    # Verify subtopic provenance
    assert len(prov["subtopics"]) == 1
    sub_prov = prov["subtopics"][0]
    assert sub_prov["subtopic_title"] == "TLB misses"
    assert sub_prov["source_page"] == 5
    assert "- TLB misses" in sub_prov["raw_text"]

def test_multiple_documents_referencing_same_topic_and_coalesce(client: TestClient, temp_db: Database):
    """Verifies multiple documents linking to the same topic and canonical COALESCE citation preservation."""
    doc_1 = create_test_doc(client, "ips", "Textbook Vol 1")
    doc_2 = create_test_doc(client, "ips", "Textbook Vol 2")

    # Ingest from doc_1
    res1 = client.post("/api/v1/topics/batch-approve", json={
        "document_id": doc_1,
        "subject_id": "ips",
        "topics": [
            {
                "title": "Inter-Process Communication",
                "subtopics": [
                    {
                        "title": "Pipes & FIFOs",
                        "source_page": 10,
                        "raw_text": "Pipes raw citation Vol 1"
                    }
                ],
                "source_pages": [10],
                "source_snippet": "Vol 1 snippet"
            }
        ]
    })
    assert res1.status_code == 200
    topic_id = res1.json()["saved_topic_ids"][0]

    # Ingest from doc_2 referencing the SAME existing topic
    res2 = client.post("/api/v1/topics/batch-approve", json={
        "document_id": doc_2,
        "subject_id": "ips",
        "topics": [
            {
                "existing_topic_id": topic_id,
                "title": "Inter-Process Communication",
                "subtopics": [
                    {
                        "title": "Pipes & FIFOs",
                        "source_page": 45,
                        "raw_text": "Pipes raw citation Vol 2"
                    }
                ],
                "source_pages": [45],
                "source_snippet": "Vol 2 snippet"
            }
        ]
    })
    assert res2.status_code == 200
    assert res2.json()["updated_topics_count"] == 1
    assert res2.json()["reused_subtopics_count"] == 1

    # Check provenance - topic must be referenced by BOTH documents
    prov = client.get(f"/api/v1/topics/{topic_id}/provenance").json()
    assert len(prov["documents"]) == 2
    doc_ids = {d["document_id"] for d in prov["documents"]}
    assert doc_1 in doc_ids and doc_2 in doc_ids

    # Check that doc_1 canonical citation is preserved in document_subtopic_links
    conn = temp_db.get_connection()
    sub_row = conn.execute("SELECT id FROM subtopics WHERE topic_id = ?;", (topic_id,)).fetchone()
    sub_id = sub_row[0]

    link1 = conn.execute(
        "SELECT source_page, raw_text FROM document_subtopic_links WHERE document_id = ? AND subtopic_id = ?;",
        (doc_1, sub_id)
    ).fetchone()
    assert link1["source_page"] == 10
    assert "Vol 1" in link1["raw_text"]

    link2 = conn.execute(
        "SELECT source_page, raw_text FROM document_subtopic_links WHERE document_id = ? AND subtopic_id = ?;",
        (doc_2, sub_id)
    ).fetchone()
    assert link2["source_page"] == 45
    assert "Vol 2" in link2["raw_text"]

def test_duplicate_approval_idempotency_repeated_approval(client: TestClient, temp_db: Database):
    """Verifies that repeatedly approving the exact same batch creates 0 duplicate topics or subtopics."""
    doc_id = create_test_doc(client, "ips", "Idempotency Doc")

    payload = {
        "document_id": doc_id,
        "subject_id": "ips",
        "topics": [
            {
                "title": "Deadlock Characterization",
                "subtopics": [
                    {"title": "Mutual Exclusion"},
                    {"title": "Hold and Wait"}
                ]
            }
        ]
    }

    # First approval
    res1 = client.post("/api/v1/topics/batch-approve", json=payload)
    assert res1.status_code == 200
    assert res1.json()["created_topics_count"] == 1
    assert res1.json()["created_subtopics_count"] == 2

    # Second approval of the identical payload
    res2 = client.post("/api/v1/topics/batch-approve", json=payload)
    assert res2.status_code == 200
    assert res2.json()["created_topics_count"] == 0, "No new topic should be created on repeated approval!"
    assert res2.json()["updated_topics_count"] == 1
    assert res2.json()["reused_subtopics_count"] == 2
    assert res2.json()["created_subtopics_count"] == 0

    # Ensure total topics in DB with that title is exactly 1
    conn = temp_db.get_connection()
    cnt = conn.execute("SELECT COUNT(*) FROM topics WHERE title = 'Deadlock Characterization';").fetchone()[0]
    assert cnt == 1

def test_never_silently_merge_active_attempt_topics(client: TestClient, temp_db: Database):
    """
    CRITICAL SAFETY REQUIREMENT:
    Never silently merge existing seeded topics or topics with active questions and attempts.
    """
    conn = temp_db.get_connection()
    # Topic 'top-ips-2' has questions and attempts in seeded database
    seed_topic = conn.execute("SELECT * FROM topics WHERE id = 'top-ips-2';").fetchone()
    assert seed_topic is not None
    seed_title = seed_topic["title"]

    # Record an attempt on q-ips-4
    att_res = client.post("/api/v1/attempts", json={
        "question_id": "q-ips-4",
        "subject_id": "ips",
        "attempt_type": "coding",
        "submitted_code": "class Solution {}",
        "is_correct": False,
        "score_percent": 0.0,
        "passed_test_cases": 0,
        "total_test_cases": 3
    })
    assert att_res.status_code in (200, 201)

    att_count_before = conn.execute(
        "SELECT COUNT(*) FROM attempts a JOIN questions q ON a.question_id = q.id WHERE q.topic_id = 'top-ips-2';"
    ).fetchone()[0]
    assert att_count_before > 0

    doc_id = create_test_doc(client, "ips", "Colliding Notes")

    # Ingest a topic with the exact same title as the active topic
    payload = {
        "document_id": doc_id,
        "subject_id": "ips",
        "topics": [
            {
                "title": seed_title,
                "description": "Attempting to merge into existing seeded topic with attempts",
                "subtopics": [{"title": "New candidate subtopic"}]
            }
        ]
    }

    res = client.post("/api/v1/topics/batch-approve", json=payload)
    assert res.status_code == 200
    data = res.json()

    # Must NOT have updated top-ips-2; must have created a distinct topic
    assert data["created_topics_count"] == 1
    assert "top-ips-2" not in data["saved_topic_ids"]
    assert len(data["potential_duplicate_warnings"]) > 0
    assert "protect student history" in data["potential_duplicate_warnings"][0]

    # Verify top-ips-2 was completely untouched
    seed_topic_after = conn.execute("SELECT * FROM topics WHERE id = 'top-ips-2';").fetchone()
    assert seed_topic_after["description"] == seed_topic["description"]
    att_count_after = conn.execute(
        "SELECT COUNT(*) FROM attempts a JOIN questions q ON a.question_id = q.id WHERE q.topic_id = 'top-ips-2';"
    ).fetchone()[0]
    assert att_count_after == att_count_before

def test_subject_isolation(client: TestClient, temp_db: Database):
    """Verifies that topics and documents are strictly validated within subject boundaries."""
    doc_id = create_test_doc(client, "ips", "IPS Material")

    # Try to approve under 'webdev' while passing a document belonging to 'ips'
    payload = {
        "document_id": doc_id,
        "subject_id": "webdev",
        "topics": [{"title": "Cross Subject Topic"}]
    }

    res = client.post("/api/v1/topics/batch-approve", json=payload)
    assert res.status_code == 400
    assert "belongs to subject 'ips', not 'webdev'" in res.json()["detail"]

    # Ensure no topic created in webdev
    conn = temp_db.get_connection()
    assert conn.execute("SELECT COUNT(*) FROM topics WHERE title = 'Cross Subject Topic';").fetchone()[0] == 0

def test_transaction_rollback_atomic_all_or_nothing(client: TestClient, temp_db: Database):
    """Verifies that if any topic or subtopic write fails, the entire transaction rolls back."""
    doc_id = create_test_doc(client, "ips", "Rollback Material")

    payload = {
        "document_id": doc_id,
        "subject_id": "ips",
        "topics": [
            {
                "temp_id": "top_valid",
                "title": "Valid First Topic Before Crash",
                "subtopics": [{"title": "Valid Subtopic"}]
            },
            {
                "temp_id": "top_invalid",
                "existing_topic_id": "non_existent_topic_id_9999",
                "title": "Invalid Second Topic Triggers Abort",
                "subtopics": []
            }
        ]
    }

    res = client.post("/api/v1/topics/batch-approve", json=payload)
    assert res.status_code in (400, 404)

    # Verify that topic 1 was NOT inserted due to transaction rollback
    conn = temp_db.get_connection()
    cnt = conn.execute("SELECT COUNT(*) FROM topics WHERE title = 'Valid First Topic Before Crash';").fetchone()[0]
    assert cnt == 0, "Atomic transaction must have rolled back the first topic!"
    sub_cnt = conn.execute("SELECT COUNT(*) FROM subtopics WHERE title = 'Valid Subtopic';").fetchone()[0]
    assert sub_cnt == 0, "Subtopics must also have rolled back!"

def test_existing_academic_records_preservation(client: TestClient, temp_db: Database):
    """Verifies that baseline student attempts, questions, and topics remain intact after approvals."""
    # Seed 3 attempts
    for i in range(3):
        client.post("/api/v1/attempts", json={
            "question_id": "q-ips-4",
            "subject_id": "ips",
            "attempt_type": "coding",
            "submitted_code": "class Solution {}",
            "is_correct": i == 2,
            "score_percent": 100.0 if i == 2 else 0.0,
            "passed_test_cases": 3 if i == 2 else 0,
            "total_test_cases": 3
        })

    conn = temp_db.get_connection()
    initial_attempts = conn.execute("SELECT COUNT(*) FROM attempts;").fetchone()[0]
    assert initial_attempts == 3

    # Ingest and approve a new topic
    doc_id = create_test_doc(client, "ips", "Preservation Check")
    res = client.post("/api/v1/topics/batch-approve", json={
        "document_id": doc_id,
        "subject_id": "ips",
        "topics": [
            {"title": "Safe Addition Topic", "subtopics": []}
        ]
    })
    assert res.status_code == 200

    # Verify attempts are still exactly 3
    final_attempts = conn.execute("SELECT COUNT(*) FROM attempts;").fetchone()[0]
    assert final_attempts == 3

def test_production_database_historical_preservation():
    """
    Read-only inspection of the official production database at ~/Library/Application Support/PracticeGO/practicego.sqlite.
    Verifies that all 10 student attempts, 5 topics, and 4 subtopics remain completely intact.
    """
    import os, sqlite3
    from pathlib import Path
    prod_path = Path(os.path.expanduser("~/Library/Application Support/PracticeGO/practicego.sqlite"))
    assert prod_path.exists()
    conn = sqlite3.connect(str(prod_path))
    cursor = conn.cursor()
    assert cursor.execute("PRAGMA integrity_check;").fetchone()[0] == "ok"
    assert cursor.execute("SELECT COUNT(*) FROM attempts;").fetchone()[0] == 10
    assert cursor.execute("SELECT COUNT(*) FROM topics WHERE id LIKE 'top-%';").fetchone()[0] == 5
    assert cursor.execute("SELECT COUNT(*) FROM topics;").fetchone()[0] >= 5
    assert cursor.execute("SELECT COUNT(*) FROM subtopics WHERE id LIKE 'sub-%';").fetchone()[0] == 4
    assert cursor.execute("SELECT COUNT(*) FROM subjects;").fetchone()[0] == 3
    conn.close()

def test_multi_document_subtopic_retrieval_deduplication(client: TestClient, temp_db: Database):
    """
    Verifies that:
    1. A subtopic referenced by multiple documents is returned exactly once in GET /topics and GET /topics/{id}.
    2. The representative citation is the canonical first citation (created_at ASC, document_id ASC).
    3. The dedicated provenance endpoint GET /topics/{id}/provenance retains all document citations.
    4. Multiple distinct subtopics remain correctly represented without cross-contamination.
    5. Repeated approval remains idempotent.
    """
    doc_1 = create_test_doc(client, "ips", "Concurrency Notes Part 1")
    doc_2 = create_test_doc(client, "ips", "Concurrency Notes Part 2")

    # Ingest from doc_1 with subtopic "Mutex Locks" and subtopic "Semaphores"
    res1 = client.post("/api/v1/topics/batch-approve", json={
        "document_id": doc_1,
        "subject_id": "ips",
        "topics": [
            {
                "title": "Thread Synchronization Primitives",
                "subtopics": [
                    {
                        "title": "Mutex Locks",
                        "source_page": 10,
                        "raw_text": "Mutex Locks - Chapter 6 (Part 1)"
                    },
                    {
                        "title": "Semaphores",
                        "source_page": 15,
                        "raw_text": "Counting Semaphores (Part 1)"
                    }
                ],
                "source_pages": [10, 15]
            }
        ]
    })
    assert res1.status_code == 200
    topic_id = res1.json()["saved_topic_ids"][0]

    # Ingest from doc_2 referencing the SAME topic and same "Mutex Locks" subtopic with a different page/text
    res2 = client.post("/api/v1/topics/batch-approve", json={
        "document_id": doc_2,
        "subject_id": "ips",
        "topics": [
            {
                "existing_topic_id": topic_id,
                "title": "Thread Synchronization Primitives",
                "subtopics": [
                    {
                        "title": "Mutex Locks",
                        "source_page": 88,
                        "raw_text": "Mutex Locks - Advanced Topics (Part 2)"
                    }
                ],
                "source_pages": [88]
            }
        ]
    })
    assert res2.status_code == 200
    assert res2.json()["updated_topics_count"] == 1
    assert res2.json()["reused_subtopics_count"] == 1

    # Verify that in document_subtopic_links, the subtopic has 2 separate rows
    conn = temp_db.get_connection()
    sub_mutex = conn.execute("SELECT id FROM subtopics WHERE topic_id = ? AND title = 'Mutex Locks';", (topic_id,)).fetchone()
    assert sub_mutex is not None
    mutex_id = sub_mutex[0]

    dsl_rows = conn.execute("SELECT * FROM document_subtopic_links WHERE subtopic_id = ?;", (mutex_id,)).fetchall()
    assert len(dsl_rows) == 2, "Expected 2 distinct document citations in document_subtopic_links!"

    # 1. Verify GET /topics returns exactly 2 subtopics (Mutex Locks and Semaphores), NOT duplicated!
    list_res = client.get("/api/v1/topics?subject_id=ips")
    assert list_res.status_code == 200
    topics = list_res.json()
    t_obj = next(t for t in topics if t["id"] == topic_id)
    assert len(t_obj["subtopics"]) == 2, f"Expected 2 subtopics, got {len(t_obj['subtopics'])} (duplication detected!)"
    sub_titles = [s["title"] for s in t_obj["subtopics"]]
    assert sub_titles == ["Mutex Locks", "Semaphores"]

    # 2. Verify representative citation is deterministic canonical first citation (page 10 from doc_1)
    mutex_sub_in_list = t_obj["subtopics"][0]
    assert mutex_sub_in_list["source_page"] == 10
    assert "Part 1" in mutex_sub_in_list["raw_text"]

    # 3. Verify GET /topics/{topic_id} also returns exactly 2 subtopics
    detail_res = client.get(f"/api/v1/topics/{topic_id}")
    assert detail_res.status_code == 200
    detail = detail_res.json()
    assert len(detail["subtopics"]) == 2
    assert [s["title"] for s in detail["subtopics"]] == ["Mutex Locks", "Semaphores"]
    assert detail["subtopics"][0]["source_page"] == 10

    # 4. Verify dedicated provenance endpoint returns BOTH citations for Mutex Locks
    prov_res = client.get(f"/api/v1/topics/{topic_id}/provenance")
    assert prov_res.status_code == 200
    prov = prov_res.json()
    mutex_prov = [s for s in prov["subtopics"] if s["subtopic_title"] == "Mutex Locks"]
    assert len(mutex_prov) == 2, "Provenance endpoint must retain all document citations!"
    prov_pages = {m["source_page"] for m in mutex_prov}
    assert prov_pages == {10, 88}

    # 5. Verify repeated approval remains idempotent
    res3 = client.post("/api/v1/topics/batch-approve", json={
        "document_id": doc_2,
        "subject_id": "ips",
        "topics": [
            {
                "existing_topic_id": topic_id,
                "title": "Thread Synchronization Primitives",
                "subtopics": [
                    {
                        "title": "Mutex Locks",
                        "source_page": 88,
                        "raw_text": "Mutex Locks - Advanced Topics (Part 2)"
                    }
                ]
            }
        ]
    })
    assert res3.status_code == 200
    assert res3.json()["created_topics_count"] == 0
    assert res3.json()["created_subtopics_count"] == 0
    assert res3.json()["reused_subtopics_count"] == 1

def test_batch_approve_with_synthetic_chunk_id_fk_safety(client: TestClient):
    """
    REGRESSION TEST: Foreign-Key Constraint Safety with Synthetic/Nonexistent Chunks.
    Proves that when subtopics have synthetic chunk IDs (such as chunk_ocr_p1 from OCR),
    TopicApprovalService safely handles foreign key resolution without crashing with
    `sqlite3.IntegrityError: FOREIGN KEY constraint failed`.
    """
    doc_id = create_test_doc(client, "ips", "OCR_Scanned_Slides.pdf")

    # Pass synthetic chunk IDs that do NOT exist in document_chunks
    res = client.post("/api/v1/topics/batch-approve", json={
        "document_id": doc_id,
        "subject_id": "ips",
        "topics": [
            {
                "temp_id": "temp_top_1",
                "title": "Time Complexity Analysis",
                "confidence_score": 0.95,
                "source_pages": [1, 2],
                "subtopics": [
                    {
                        "title": "Big O Notation",
                        "source_page": 1,
                        "source_chunk_id": "chunk_ocr_p1", # Non-existent chunk ID!
                        "raw_text": "Definition of Big O notation"
                    },
                    {
                        "title": "Worst-case Growth",
                        "source_page": 2,
                        "source_chunk_id": "nonexistent_chunk_xyz", # Non-existent chunk ID!
                        "raw_text": "Upper bound and worst-case growth"
                    }
                ]
            }
        ],
        "rejected_temp_ids": []
    })

    assert res.status_code == 200, f"Approval must succeed without foreign-key failure: {res.text}"
    data = res.json()
    assert data["success"] is True
    assert data["approved_topics_count"] == 1
    assert data["created_topics_count"] == 1
    assert data["created_subtopics_count"] == 2

    # Verify provenance persistence: subtopics exist in DB and links are created safely
    topic_id = data["saved_topic_ids"][0]
    prov_res = client.get(f"/api/v1/topics/{topic_id}/provenance")
    assert prov_res.status_code == 200
    prov = prov_res.json()
    assert len(prov["subtopics"]) == 2
    sub_titles = [s["subtopic_title"] for s in prov["subtopics"]]
    assert "Big O Notation" in sub_titles
    assert "Worst-case Growth" in sub_titles

def test_batch_approve_prerequisite_safety_when_prereq_missing(client: TestClient):
    """
    REGRESSION TEST: Foreign-Key Safety with Rejected or Missing Prerequisites.
    Proves that when a topic declares an explicit prerequisite that was rejected by the
    student and not saved to the topics table, TopicApprovalService does not raise a
    FOREIGN KEY constraint failed error on topic_prerequisites.
    """
    doc_id = create_test_doc(client, "ips", "Advanced_Algorithms.txt")

    res = client.post("/api/v1/topics/batch-approve", json={
        "document_id": doc_id,
        "subject_id": "ips",
        "topics": [
            {
                "temp_id": "temp_top_approved",
                "title": "Advanced Dynamic Programming",
                "confidence_score": 0.95,
                "explicit_prerequisites": ["Nonexistent Or Rejected Topic"],
                "subtopics": [
                    {
                        "title": "Memoization Techniques",
                        "source_page": 1,
                        "raw_text": "Memoization vs Tabulation"
                    }
                ]
            }
        ],
        "rejected_temp_ids": ["temp_top_rejected"]
    })

    assert res.status_code == 200, f"Batch approval must not fail when prerequisite is missing: {res.text}"
    data = res.json()
    assert data["success"] is True
    assert data["approved_topics_count"] == 1
    assert data["rejected_topics_count"] == 1

