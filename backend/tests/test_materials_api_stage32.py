import io
import pytest
from fastapi.testclient import TestClient

from app.database.connection import Database
from app.database.repositories.documents import DocumentsRepository
from tests.test_materials_stage31 import make_pdf

def test_upload_valid_pdf_success(client: TestClient, temp_db: Database):
    """
    Verifies POST /api/v1/materials/upload with a valid multi-page searchable PDF:
    - Returns 201 Created.
    - Persists document and sequential chunks.
    - Returns DocumentResponse schema.
    """
    pdf_bytes = make_pdf([
        "Page 1: Introduction to Java Data Types",
        "Page 2: Object-Oriented Principles in Java",
        "Page 3: Polymorphism and Dynamic Method Dispatch"
    ])

    files = {"file": ("Java_Module_1.pdf", io.BytesIO(pdf_bytes), "application/pdf")}
    data = {"subject_id": "ips"}

    res = client.post("/api/v1/materials/upload", files=files, data=data)
    assert res.status_code == 201, res.text
    payload = res.json()

    assert payload["subject_id"] == "ips"
    assert payload["filename"] == "Java_Module_1.pdf"
    assert payload["mime_type"] == "application/pdf"
    assert payload["page_count"] == 3
    assert payload["is_duplicate"] is False
    assert payload["status"] == "created"
    assert payload["id"].startswith("doc_ips_")

    # Verify SQLite rows
    conn = temp_db.get_connection()
    doc_row = conn.execute("SELECT * FROM documents WHERE id = ?;", (payload["id"],)).fetchone()
    assert doc_row is not None
    assert doc_row["filename"] == "Java_Module_1.pdf"
    assert doc_row["page_count"] == 3

    chunk_rows = conn.execute(
        "SELECT * FROM document_chunks WHERE document_id = ? ORDER BY chunk_index ASC;",
        (payload["id"],)
    ).fetchall()
    assert len(chunk_rows) == 3
    assert "Introduction to Java Data Types" in chunk_rows[0]["content"]
    assert "Polymorphism" in chunk_rows[2]["content"]

def test_upload_duplicate_pdf_reuse(client: TestClient, temp_db: Database):
    """
    Verifies that uploading the identical PDF twice:
    - First upload returns 201 Created.
    - Second upload returns 200 OK with is_duplicate=True.
    - Exactly 1 document record and 1 set of chunks persist.
    """
    pdf_bytes = make_pdf(["Algorithms Lecture: Graph Traversal BFS and DFS"])

    files1 = {"file": ("algo_lecture.pdf", io.BytesIO(pdf_bytes), "application/pdf")}
    res1 = client.post("/api/v1/materials/upload", files=files1, data={"subject_id": "ips"})
    assert res1.status_code == 201
    doc1 = res1.json()

    # Upload identical bytes under a different filename
    files2 = {"file": ("my_algo_notes.pdf", io.BytesIO(pdf_bytes), "application/pdf")}
    res2 = client.post("/api/v1/materials/upload", files=files2, data={"subject_id": "ips"})
    assert res2.status_code == 200
    doc2 = res2.json()

    assert doc2["id"] == doc1["id"]
    assert doc2["is_duplicate"] is True
    assert doc2["status"] == "duplicate_detected"

    # Verify database counts
    conn = temp_db.get_connection()
    doc_count = conn.execute("SELECT COUNT(*) FROM documents WHERE id = ?;", (doc1["id"],)).fetchone()[0]
    chunk_count = conn.execute("SELECT COUNT(*) FROM document_chunks WHERE document_id = ?;", (doc1["id"],)).fetchone()[0]
    assert doc_count == 1
    assert chunk_count == 1

def test_upload_fake_pdf_rejected(client: TestClient):
    """Verifies that a file named .pdf lacking the %PDF- magic bytes is rejected with 400 Bad Request."""
    fake_exe = b"MZ\x90\x00\x03\x00\x00\x00Fake payload disguised as a PDF"
    files = {"file": ("malicious.pdf", io.BytesIO(fake_exe), "application/pdf")}
    res = client.post("/api/v1/materials/upload", files=files, data={"subject_id": "ips"})
    assert res.status_code == 400
    assert "Magic byte header '%PDF-' missing" in res.json()["detail"]

def test_upload_empty_file_rejected(client: TestClient):
    """Verifies that 0-byte uploaded files are rejected with 400 Bad Request."""
    files = {"file": ("empty.pdf", io.BytesIO(b""), "application/pdf")}
    res = client.post("/api/v1/materials/upload", files=files, data={"subject_id": "ips"})
    assert res.status_code == 400
    assert "0 bytes" in res.json()["detail"]

def test_upload_oversize_file_rejected(client: TestClient):
    """Verifies that uploaded files exceeding 25 MB are rejected with 413 Payload Too Large."""
    oversize_bytes = b"%PDF-" + b"0" * (25 * 1024 * 1024 + 50)
    files = {"file": ("huge.pdf", io.BytesIO(oversize_bytes), "application/pdf")}
    res = client.post("/api/v1/materials/upload", files=files, data={"subject_id": "ips"})
    assert res.status_code == 413
    assert "25 MB" in res.json()["detail"]

def test_upload_unsupported_extension_rejected(client: TestClient):
    """Verifies that non-PDF, non-TXT, non-MD file formats are rejected with 400 Bad Request."""
    files = {"file": ("syllabus.docx", io.BytesIO(b"dummy binary docx content"), "application/octet-stream")}
    res = client.post("/api/v1/materials/upload", files=files, data={"subject_id": "ips"})
    assert res.status_code == 400
    assert "Unsupported file format" in res.json()["detail"]

def test_upload_nonexistent_subject_rejected(client: TestClient):
    """Verifies that uploading to an invalid/non-existent subject returns 404 Not Found."""
    pdf_bytes = make_pdf(["Page content"])
    files = {"file": ("syllabus.pdf", io.BytesIO(pdf_bytes), "application/pdf")}
    res = client.post("/api/v1/materials/upload", files=files, data={"subject_id": "nonexistent_subject_999"})
    assert res.status_code == 404
    assert "does not exist" in res.json()["detail"]

def test_upload_malformed_pdf_rejected(client: TestClient):
    """Verifies that corrupted PDF bytes trigger 422 Unprocessable Entity."""
    corrupted_pdf = b"%PDF-1.4\nCorrupt PDF cross reference table broken bytes \x00\xff"
    files = {"file": ("corrupt.pdf", io.BytesIO(corrupted_pdf), "application/pdf")}
    res = client.post("/api/v1/materials/upload", files=files, data={"subject_id": "ips"})
    assert res.status_code == 422
    assert "PDF extraction failed" in res.json()["detail"]

def test_post_text_notes_success(client: TestClient, temp_db: Database):
    """
    Verifies POST /api/v1/materials/text for plain text lecture notes:
    - Returns 201 Created.
    - Sets mime_type to text/plain.
    - Generates 1 chunk with the text content.
    """
    notes_payload = {
        "subject_id": "ips",
        "title": "Java Threading and Concurrency Notes",
        "text_content": "Thread lifecycle: New, Runnable, Blocked, Waiting, Terminated.\nUse synchronized blocks."
    }

    res = client.post("/api/v1/materials/text", json=notes_payload)
    assert res.status_code == 201, res.text
    payload = res.json()

    assert payload["subject_id"] == "ips"
    assert payload["filename"] == "Java_Threading_and_Concurrency_Notes.txt"
    assert payload["mime_type"] == "text/plain"
    assert payload["page_count"] == 1
    assert payload["is_duplicate"] is False
    assert payload["status"] == "created"

    # Verify chunk in SQLite
    conn = temp_db.get_connection()
    chunks = conn.execute("SELECT * FROM document_chunks WHERE document_id = ?;", (payload["id"],)).fetchall()
    assert len(chunks) == 1
    assert "Thread lifecycle" in chunks[0]["content"]

def test_post_markdown_notes_success(client: TestClient):
    """Verifies POST /api/v1/materials/text with .md extension in title assigns text/markdown."""
    md_payload = {
        "subject_id": "webdev",
        "title": "React Hooks Overview.md",
        "text_content": "# React Hooks\n\n- `useState`: local component state\n- `useEffect`: side effects"
    }

    res = client.post("/api/v1/materials/text", json=md_payload)
    assert res.status_code == 201
    payload = res.json()
    assert payload["mime_type"] == "text/markdown"
    assert payload["filename"] == "React_Hooks_Overview.md"

def test_post_text_duplicate_detection(client: TestClient):
    """Verifies duplicate text ingestion returns 200 OK with is_duplicate=True."""
    payload = {
        "subject_id": "ips",
        "title": "Duplicate Notes Test",
        "text_content": "Identical notes content for deduplication verification."
    }

    res1 = client.post("/api/v1/materials/text", json=payload)
    assert res1.status_code == 201
    doc1 = res1.json()

    res2 = client.post("/api/v1/materials/text", json=payload)
    assert res2.status_code == 200
    doc2 = res2.json()

    assert doc2["id"] == doc1["id"]
    assert doc2["is_duplicate"] is True
    assert doc2["status"] == "duplicate_detected"

def test_post_text_validation_errors(client: TestClient):
    """Verifies validation errors on POST /api/v1/materials/text."""
    # 1. Non-existent subject -> 404
    res = client.post("/api/v1/materials/text", json={
        "subject_id": "nonexistent_sub",
        "title": "Title",
        "text_content": "Content"
    })
    assert res.status_code == 404

    # 2. Empty title -> 422 or 400
    res = client.post("/api/v1/materials/text", json={
        "subject_id": "ips",
        "title": "",
        "text_content": "Content"
    })
    assert res.status_code in (400, 422)

    # 3. Empty text -> 422 or 400
    res = client.post("/api/v1/materials/text", json={
        "subject_id": "ips",
        "title": "Title",
        "text_content": "   "
    })
    assert res.status_code in (400, 422)

def test_list_materials(client: TestClient):
    """
    Verifies GET /api/v1/materials:
    - Lists materials across all subjects.
    - Filters by subject_id.
    - Returns 404 when filtering by non-existent subject.
    """
    # Ingest 1 doc for ips and 1 for webdev
    pdf_ips = make_pdf(["IPS Syllabus Content"])
    pdf_web = make_pdf(["WebDev Syllabus Content"])

    client.post("/api/v1/materials/upload", files={"file": ("ips_syl.pdf", io.BytesIO(pdf_ips), "application/pdf")}, data={"subject_id": "ips"})
    client.post("/api/v1/materials/upload", files={"file": ("web_syl.pdf", io.BytesIO(pdf_web), "application/pdf")}, data={"subject_id": "webdev"})

    # List all
    res_all = client.get("/api/v1/materials")
    assert res_all.status_code == 200
    items_all = res_all.json()
    assert len(items_all) >= 2

    # Filter ips
    res_ips = client.get("/api/v1/materials?subject_id=ips")
    assert res_ips.status_code == 200
    items_ips = res_ips.json()
    assert all(item["subject_id"] == "ips" for item in items_ips)

    # Filter non-existent
    res_none = client.get("/api/v1/materials?subject_id=unknown_subject_id")
    assert res_none.status_code == 404

def test_get_material_detail_with_chunks(client: TestClient):
    """
    Verifies GET /api/v1/materials/{id}:
    - Returns full document detail with chunks array and extracted text.
    """
    pdf_bytes = make_pdf([
        "Chapter 1: Microservices Architecture",
        "Chapter 2: Event-Driven Systems"
    ])
    upload_res = client.post(
        "/api/v1/materials/upload",
        files={"file": ("arch.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
        data={"subject_id": "ips"}
    )
    doc_id = upload_res.json()["id"]

    res = client.get(f"/api/v1/materials/{doc_id}")
    assert res.status_code == 200
    detail = res.json()

    assert detail["id"] == doc_id
    assert detail["filename"] == "arch.pdf"
    assert "extracted_text" in detail
    assert "Chapter 1: Microservices" in detail["extracted_text"]
    assert len(detail["chunks"]) == 2
    assert detail["chunks"][0]["page_number"] == 1
    assert "Microservices Architecture" in detail["chunks"][0]["content"]
    assert detail["chunks"][1]["page_number"] == 2
    assert "Event-Driven Systems" in detail["chunks"][1]["content"]

def test_get_material_not_found(client: TestClient):
    """Verifies GET /api/v1/materials/{id} returns 404 for unknown IDs."""
    res = client.get("/api/v1/materials/doc_ips_unknown_99999999999999999999999999999999")
    assert res.status_code == 404
    assert "not found" in res.json()["detail"].lower()

def test_materials_api_loopback_bearer_auth(client: TestClient):
    """
    Verifies security enforcement on materials API:
    - Missing token -> 401 Unauthorized
    - Invalid token -> 401 Unauthorized
    - Unauthorized Origin -> 403 Forbidden
    """
    # 1. Missing Authorization header
    res_no_auth = client.get("/api/v1/materials", headers={"Authorization": ""})
    assert res_no_auth.status_code == 401

    # 2. Invalid Bearer token
    res_bad_token = client.get("/api/v1/materials", headers={"Authorization": "Bearer bad-token-12345"})
    assert res_bad_token.status_code == 401

    # 3. Forbidden Origin
    res_bad_origin = client.get("/api/v1/materials", headers={"Origin": "http://evil-attacker.com"})
    assert res_bad_origin.status_code == 403
    assert "Origin is not permitted" in res_bad_origin.json()["detail"]

def test_documents_repository_direct_queries(temp_db: Database):
    """
    Direct unit tests for DocumentsRepository methods:
    - count()
    - get_all()
    - get_by_id() with and without chunks
    - get_chunks()
    """
    repo = DocumentsRepository(temp_db)
    assert repo.count() == 0

    conn = temp_db.get_connection()
    conn.execute(
        """
        INSERT INTO documents (
            id, subject_id, filename, file_path, mime_type, file_size_bytes,
            page_count, ocr_engine_used, extracted_text, created_at
        ) VALUES (
            'doc_test_1', 'ips', 'test1.pdf', '/path/test1.pdf', 'application/pdf',
            1024, 2, NULL, 'Extracted text 1', '2026-11-04T00:00:00Z'
        );
        """
    )
    conn.execute(
        """
        INSERT INTO document_chunks (
            id, document_id, chunk_index, page_number, content, token_count, created_at
        ) VALUES (
            'chk_1', 'doc_test_1', 1, 1, 'Chunk 1 content', 3, '2026-11-04T00:00:00Z'
        );
        """
    )
    conn.commit()

    assert repo.count() == 1
    assert repo.count(subject_id="ips") == 1
    assert repo.count(subject_id="webdev") == 0

    all_docs = repo.get_all()
    assert len(all_docs) == 1
    assert all_docs[0]["id"] == "doc_test_1"
    assert "extracted_text" not in all_docs[0] # Excluded for listing performance
    assert "file_path" not in all_docs[0]      # Omitted for API privacy

    doc_without_chunks = repo.get_by_id("doc_test_1", include_chunks=False)
    assert doc_without_chunks is not None
    assert "chunks" not in doc_without_chunks
    assert doc_without_chunks["extracted_text"] == "Extracted text 1"
    assert "file_path" not in doc_without_chunks # Omitted by default for privacy

    # Internal callers can explicitly request file_path
    doc_internal = repo.get_by_id("doc_test_1", include_file_path=True)
    assert doc_internal is not None
    assert doc_internal["file_path"] == "/path/test1.pdf"

    doc_with_chunks = repo.get_by_id("doc_test_1", include_chunks=True)
    assert doc_with_chunks is not None
    assert len(doc_with_chunks["chunks"]) == 1
    assert doc_with_chunks["chunks"][0]["content"] == "Chunk 1 content"
    assert "file_path" not in doc_with_chunks

    chunks = repo.get_chunks("doc_test_1")
    assert len(chunks) == 1
    assert chunks[0]["id"] == "chk_1"

def test_materials_api_privacy_no_file_path_exposure(client: TestClient):
    """
    CRITICAL PRIVACY TEST:
    Proves that absolute local filesystem paths are NEVER exposed through:
    1. POST /api/v1/materials/upload
    2. POST /api/v1/materials/text
    3. GET /api/v1/materials
    4. GET /api/v1/materials/{id}
    """
    # 1. POST /upload
    pdf_bytes = make_pdf(["Privacy Verification Page 1"])
    files = {"file": ("privacy_test.pdf", io.BytesIO(pdf_bytes), "application/pdf")}
    upload_res = client.post("/api/v1/materials/upload", files=files, data={"subject_id": "ips"})
    assert upload_res.status_code == 201
    upload_data = upload_res.json()
    assert "file_path" not in upload_data, "POST /upload must not expose file_path"
    doc_id = upload_data["id"]

    # 2. POST /text
    text_res = client.post("/api/v1/materials/text", json={
        "subject_id": "ips",
        "title": "Privacy Notes.txt",
        "text_content": "Internal notes content"
    })
    assert text_res.status_code == 201
    text_data = text_res.json()
    assert "file_path" not in text_data, "POST /text must not expose file_path"

    # 3. GET /materials (List)
    list_res = client.get("/api/v1/materials?subject_id=ips")
    assert list_res.status_code == 200
    list_data = list_res.json()
    assert len(list_data) >= 2
    for item in list_data:
        assert "file_path" not in item, f"GET /materials item {item.get('id')} exposed file_path"

    # 4. GET /materials/{id} (Detail)
    detail_res = client.get(f"/api/v1/materials/{doc_id}")
    assert detail_res.status_code == 200
    detail_data = detail_res.json()
    assert "file_path" not in detail_data, f"GET /materials/{doc_id} exposed file_path"
    assert "extracted_text" in detail_data
    assert "chunks" in detail_data

def test_get_document_hierarchy_pdf_centric(client: TestClient):
    """
    Verifies GET /api/v1/materials/{document_id}/hierarchy:
    - Returns structured Units -> Chapters -> Topics -> Subtopics for that specific PDF.
    - Prevents subtopics from being elevated to chapters.
    - Isolates topics belonging strictly to the requested document.
    """
    # 1. Ingest document
    pdf_bytes = make_pdf(["Unit 1: Foundations\nChapter 1: Asymptotic Analysis\n1.1 Big-O\n- Definition\n- Tight Bounds"])
    files = {"file": ("hierarchy_test.pdf", io.BytesIO(pdf_bytes), "application/pdf")}
    res = client.post("/api/v1/materials/upload", files=files, data={"subject_id": "ips"})
    assert res.status_code == 201
    doc_id = res.json()["id"]

    # 2. Extract and approve topics
    parse_res = client.post(f"/api/v1/materials/{doc_id}/extract-topics")
    assert parse_res.status_code == 200
    staged = parse_res.json()["topics"]
    assert len(staged) >= 1

    approve_payload = {
        "document_id": doc_id,
        "subject_id": "ips",
        "topics": [{
            "temp_id": st["temp_id"],
            "title": st["title"],
            "unit_title": st.get("unit_title") or "Unit 1",
            "chapter_title": st.get("chapter_title") or "Chapter 1",
            "description": "Approved description",
            "learning_status": "not_started",
            "sort_order": st.get("sort_order", 1),
            "source_pages": [1],
            "source_chunk_ids": [],
            "source_snippet": "Sample snippet",
            "subtopics": [
                {"title": "Subtopic A", "sort_order": 1, "source_page": 1},
                {"title": "Subtopic B", "sort_order": 2, "source_page": 1}
            ]
        } for st in staged[:1]]
    }

    app_res = client.post("/api/v1/topics/batch-approve", json=approve_payload)
    assert app_res.status_code == 200

    # 3. Query document hierarchy
    hier_res = client.get(f"/api/v1/materials/{doc_id}/hierarchy")
    assert hier_res.status_code == 200
    h_data = hier_res.json()
    assert h_data["document_id"] == doc_id
    assert h_data["filename"] == "hierarchy_test.pdf"
    assert h_data["total_topics"] >= 1
    assert h_data["total_subtopics"] == 2
    assert len(h_data["units"]) >= 1

    # Verify hierarchy grouping
    first_unit = h_data["units"][0]
    assert len(first_unit["chapters"]) >= 1
    first_chap = first_unit["chapters"][0]
    assert len(first_chap["topics"]) >= 1
    first_top = first_chap["topics"][0]
    assert len(first_top["subtopics"]) == 2
    assert first_top["subtopics"][0]["title"] == "Subtopic A"
    assert first_top["subtopics"][1]["title"] == "Subtopic B"

