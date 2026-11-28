import os
import time
import hashlib
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import pytest

from app.database.connection import Database
from app.services.material import (
    MaterialService,
    MaterialValidationError,
    MaterialProcessingError,
    MaterialIntegrityError,
    ExtractionTimeoutError,
    sanitize_filename
)

def make_pdf(pages_text: list[str]) -> bytes:
    """
    Constructs a well-formed, valid multi-page PDF in raw bytes
    with exact cross-reference table and searchable font definitions.
    """
    objects = []
    page_count = len(pages_text)
    page_obj_ids = [3 + i * 2 for i in range(page_count)]
    content_obj_ids = [4 + i * 2 for i in range(page_count)]
    font_obj_id = 3 + page_count * 2

    catalog = b"<< /Type /Catalog /Pages 2 0 R >>"
    kids_str = " ".join(f"{pid} 0 R" for pid in page_obj_ids)
    pages_obj = f"<< /Type /Pages /Kids [{kids_str}] /Count {page_count} >>".encode()

    objects.append((1, catalog))
    objects.append((2, pages_obj))

    for idx, text in enumerate(pages_text):
        p_id = page_obj_ids[idx]
        c_id = content_obj_ids[idx]
        p_obj = f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {c_id} 0 R /Resources << /Font << /F1 {font_obj_id} 0 R >> >> >>".encode()
        safe_text = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream = f"BT\n/F1 12 Tf\n72 712 Td\n({safe_text}) Tj\nET\n".encode("latin1", errors="replace")
        c_obj = f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream"
        objects.append((p_id, p_obj))
        objects.append((c_id, c_obj))

    font_obj = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"
    objects.append((font_obj_id, font_obj))

    objects.sort(key=lambda x: x[0])

    buf = bytearray()
    buf.extend(b"%PDF-1.4\n")
    offsets = {}
    for obj_id, data in objects:
        offsets[obj_id] = len(buf)
        buf.extend(f"{obj_id} 0 obj\n".encode())
        buf.extend(data)
        buf.extend(b"\nendobj\n")

    xref_offset = len(buf)
    buf.extend(f"xref\n0 {len(objects) + 1}\n".encode())
    buf.extend(b"0000000000 65535 f \n")
    for obj_id in range(1, len(objects) + 1):
        buf.extend(f"{offsets[obj_id]:010d} 00000 n \n".encode())

    buf.extend(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode())
    return bytes(buf)

@pytest.fixture
def material_env(temp_db: Database, tmp_path: Path):
    """Provides a fresh isolated materials directory and service."""
    mat_dir = tmp_path / "materials"
    mat_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(mat_dir, 0o700)
    service = MaterialService(materials_dir=mat_dir)
    return service, mat_dir, temp_db

def test_pdf_upload_and_page_extraction(material_env):
    """Verifies valid multi-page searchable PDF ingestion, chunks, and 0600 mode."""
    service, mat_dir, db = material_env

    pdf_bytes = make_pdf([
        "Unit 1: Introduction to Object Oriented Programming in Java",
        "Unit 2: Inheritance, Polymorphism and Abstract Classes",
        "Unit 3: Exception Handling, Streams and File IO"
    ])

    result = service.store_material(pdf_bytes, "IPS_Java_Syllabus.pdf", "ips", db)

    assert result["status"] == "created"
    assert result["is_duplicate"] is False
    assert result["document"]["page_count"] == 3
    assert result["document"]["subject_id"] == "ips"

    # Verify canonical file permissions on disk
    canonical_file = Path(result["canonical_path"])
    assert canonical_file.exists()
    assert oct(canonical_file.stat().st_mode & 0o777) == "0o600"

    # Verify SQLite database entries
    conn = db.get_connection()
    doc_row = conn.execute("SELECT * FROM documents WHERE id = ?;", (result["document"]["id"],)).fetchone()
    assert doc_row is not None
    assert doc_row["filename"] == "IPS_Java_Syllabus.pdf"
    assert doc_row["page_count"] == 3

    chunk_rows = conn.execute(
        "SELECT * FROM document_chunks WHERE document_id = ? ORDER BY page_number ASC;",
        (result["document"]["id"],)
    ).fetchall()
    assert len(chunk_rows) == 3
    assert "Introduction to Object Oriented" in chunk_rows[0]["content"]
    assert "Inheritance" in chunk_rows[1]["content"]
    assert "Exception Handling" in chunk_rows[2]["content"]

def test_mime_and_magic_byte_validation(material_env):
    """Verifies rejection of non-PDFs, empty content, and unsupported extensions."""
    service, _, db = material_env

    # 1. Empty content
    with pytest.raises(MaterialValidationError, match="0 bytes"):
        service.store_material(b"", "empty.pdf", "ips", db)

    # 2. Fake PDF (missing %PDF- magic bytes)
    fake_exe = b"MZ\x90\x00\x03\x00\x00\x00Fake executable masquerading as PDF"
    with pytest.raises(MaterialValidationError, match="Magic byte header"):
        service.store_material(fake_exe, "malicious.pdf", "ips", db)

    # 3. Unsupported extension
    with pytest.raises(MaterialValidationError, match="Unsupported file format"):
        service.store_material(b"Some text", "syllabus.docx", "ips", db)

    # 4. Invalid UTF-8 text document
    with pytest.raises(MaterialValidationError, match="UTF-8"):
        service.store_material(b"\xff\xfe\x00\x00Invalid UTF-8", "notes.txt", "ips", db)

def test_malformed_pdf_handling(material_env):
    """Verifies corrupted PDF raises MaterialProcessingError and cleans temporary files."""
    service, mat_dir, db = material_env

    # Valid magic bytes but corrupted PDF payload
    corrupted_bytes = b"%PDF-1.4\nCorrupted binary junk that cannot be parsed by pypdf \x00\xff\xfe"

    with pytest.raises(MaterialProcessingError):
        service.store_material(corrupted_bytes, "corrupted.pdf", "ips", db)

    # Ensure no leftover files
    leftovers = list(mat_dir.glob(".upload_*.tmp")) + list(mat_dir.glob(".extract_*.json"))
    assert len(leftovers) == 0

def _dummy_slow_worker(pdf_path: str, result_path: str, msg_queue, *args):
    """Top-level dummy worker that sleeps 2.0s to simulate timeout."""
    time.sleep(2.0)
    try:
        msg_queue.put({"status": "completed"})
    except Exception:
        pass

def test_file_size_limit_enforcement(material_env):
    """Verifies rejection of files exceeding 25 MB."""
    service, _, db = material_env

    oversize_bytes = b"%PDF-" + b"0" * (25 * 1024 * 1024 + 10)
    with pytest.raises(MaterialValidationError, match="25 MB"):
        service.store_material(oversize_bytes, "huge.pdf", "ips", db)

def test_decompression_resource_limits(material_env):
    """Verifies per-page and total text quotas halt decompression bombs."""
    _, mat_dir, db = material_env

    # Configure service with strict 100-byte per-page quota
    service = MaterialService(materials_dir=mat_dir, max_text_per_page=100)

    pdf_bytes = make_pdf(["A" * 200])  # Exceeds 100 bytes
    with pytest.raises(MaterialProcessingError, match="exceeded maximum text budget"):
        service.store_material(pdf_bytes, "bomb.pdf", "ips", db)

def test_extraction_worker_timeout_enforcement(material_env, monkeypatch):
    """Verifies worker exceeding deadline is killed with SIGKILL and temp file cleaned."""
    _, mat_dir, db = material_env

    # Configure service with tight 0.2s timeout deadline
    service = MaterialService(materials_dir=mat_dir, extraction_timeout=0.2)

    import app.services.material as mat_module
    monkeypatch.setattr(mat_module, "_extract_pdf_worker", _dummy_slow_worker)

    pdf_bytes = make_pdf(["Simple page"])
    with pytest.raises(ExtractionTimeoutError, match="exceeded hard 0.2s deadline"):
        service.store_material(pdf_bytes, "slow.pdf", "ips", db)

    # Ensure ephemeral extract and upload files unlinked
    assert len(list(mat_dir.glob(".extract_*.json"))) == 0

def test_deadlock_free_large_extraction(material_env):
    """Verifies that large text extraction (>64 KB) does not block or deadlock worker."""
    service, mat_dir, db = material_env

    # Generate PDF with 10 pages, each 8 KB text (~80 KB total > 64 KB kernel pipe buffer)
    large_pages = [f"Page {i} content: " + ("The quick brown fox jumps over the lazy dog. " * 180) for i in range(10)]
    pdf_bytes = make_pdf(large_pages)

    result = service.store_material(pdf_bytes, "large_doc.pdf", "ips", db)
    assert result["status"] == "created"
    assert result["document"]["page_count"] == 10

    # Ensure ephemeral extraction file was unlinked after reading
    assert len(list(mat_dir.glob(".extract_*.json"))) == 0

def test_simultaneous_identical_uploads_concurrency(material_env):
    """
    CRITICAL CONCURRENCY TEST:
    Simulates 8 concurrent threads uploading the exact same PDF bytes for the same subject.
    Asserts:
    1. Exactly ONE document record is created in SQLite.
    2. Exactly ONE canonical file exists on disk.
    3. All threads return cleanly (one 'created', seven 'duplicate_detected').
    4. Zero file overwrites or lock leaks occur.
    """
    service, mat_dir, db = material_env

    pdf_bytes = make_pdf([
        "Concurrency Page 1: Thread safety and advisory file locking",
        "Concurrency Page 2: Deduplication under race conditions"
    ])

    results = []

    def upload_task(idx: int):
        # Even with different original filenames, the content hash is identical
        filename = f"concurrent_upload_{idx}.pdf"
        return service.store_material(pdf_bytes, filename, "ips", db)

    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = [executor.submit(upload_task, i) for i in range(8)]
        for f in futures:
            results.append(f.result())

    # Check status distribution
    created_count = sum(1 for r in results if r["status"] == "created")
    duplicate_count = sum(1 for r in results if r["status"] == "duplicate_detected")

    assert created_count == 1, f"Expected 1 created, got {created_count}"
    assert duplicate_count == 7, f"Expected 7 duplicates, got {duplicate_count}"

    # Verify exactly 1 row in SQLite documents
    full_sha = hashlib.sha256(pdf_bytes).hexdigest()
    doc_id = f"doc_ips_{full_sha}"
    conn = db.get_connection()
    doc_count = conn.execute("SELECT COUNT(*) FROM documents WHERE id = ?;", (doc_id,)).fetchone()[0]
    assert doc_count == 1

    # Verify exactly 2 chunks exist (not 2 * 8 = 16)
    chunk_count = conn.execute("SELECT COUNT(*) FROM document_chunks WHERE document_id = ?;", (doc_id,)).fetchone()[0]
    assert chunk_count == 2

    # Verify exactly 1 canonical file on disk
    canonical_files = list(mat_dir.glob(f"{full_sha}_*.pdf"))
    assert len(canonical_files) == 1

    # Verify no dangling temporary files
    dangling_tmps = list(mat_dir.glob(".upload_*.tmp")) + list(mat_dir.glob(".extract_*.json"))
    assert len(dangling_tmps) == 0

def test_canonical_path_reuse_different_filenames(material_env):
    """
    Verifies that uploading the identical file under a different filename
    reuses the database row and canonical file path without creating a second copy.
    """
    service, mat_dir, db = material_env

    pdf_bytes = make_pdf(["Chapter 1: Principles of Compiler Design"])
    full_sha = hashlib.sha256(pdf_bytes).hexdigest()

    # Ingest under first filename
    res1 = service.store_material(pdf_bytes, "lecture_slides.pdf", "ips", db)
    assert res1["status"] == "created"
    assert res1["is_duplicate"] is False
    first_path = res1["canonical_path"]

    # Ingest under second filename
    res2 = service.store_material(pdf_bytes, "my_personal_notes.pdf", "ips", db)
    assert res2["status"] == "duplicate_detected"
    assert res2["is_duplicate"] is True
    assert res2["canonical_path"] == first_path

    # Only one file on disk
    files_on_disk = [f for f in mat_dir.iterdir() if not f.name.startswith(".")]
    assert len(files_on_disk) == 1
    assert files_on_disk[0].name == f"{full_sha}_lecture_slides.pdf"

def test_subject_isolation_identical_file(material_env):
    """
    Verifies that uploading the identical PDF to different subjects creates distinct
    subject-isolated records without collisions or overwrites.
    """
    service, _, db = material_env

    pdf_bytes = make_pdf(["Course Syllabus: Shared prerequisite material"])
    full_sha = hashlib.sha256(pdf_bytes).hexdigest()

    res_ips = service.store_material(pdf_bytes, "prereq.pdf", "ips", db)
    res_web = service.store_material(pdf_bytes, "prereq.pdf", "webdev", db)

    assert res_ips["document"]["id"] == f"doc_ips_{full_sha}"
    assert res_web["document"]["id"] == f"doc_webdev_{full_sha}"
    assert res_ips["document"]["id"] != res_web["document"]["id"]

    conn = db.get_connection()
    ips_chunks = conn.execute("SELECT COUNT(*) FROM document_chunks WHERE document_id = ?;", (res_ips["document"]["id"],)).fetchone()[0]
    web_chunks = conn.execute("SELECT COUNT(*) FROM document_chunks WHERE document_id = ?;", (res_web["document"]["id"],)).fetchone()[0]
    assert ips_chunks == 1
    assert web_chunks == 1

def test_missing_physical_file_recovery(material_env):
    """
    Verifies that if a physical file is missing from disk but recorded in DB,
    a subsequent upload restores the file directly to the canonical path with 0600 mode.
    """
    service, mat_dir, db = material_env

    pdf_bytes = make_pdf(["Section 4.1: Database Recovery Protocols"])
    res = service.store_material(pdf_bytes, "recovery.pdf", "ips", db)
    canonical_file = Path(res["canonical_path"])
    assert canonical_file.exists()

    # Simulate accidental physical file deletion
    canonical_file.unlink()
    assert not canonical_file.exists()

    # Re-upload
    res_restored = service.store_material(pdf_bytes, "recovery.pdf", "ips", db)
    assert res_restored["status"] == "restored"
    assert res_restored["is_duplicate"] is True
    assert canonical_file.exists()
    assert oct(canonical_file.stat().st_mode & 0o777) == "0o600"
    assert hashlib.sha256(canonical_file.read_bytes()).hexdigest() == hashlib.sha256(pdf_bytes).hexdigest()

def test_integrity_error_on_hash_mismatch(material_env):
    """
    Verifies MaterialIntegrityError is raised if existing file on disk has been corrupted/tampered.
    """
    service, mat_dir, db = material_env

    pdf_bytes = make_pdf(["Original clean content"])
    res = service.store_material(pdf_bytes, "integrity.pdf", "ips", db)
    canonical_file = Path(res["canonical_path"])

    # Tamper with the physical file on disk
    with open(canonical_file, "wb") as f:
        f.write(b"%PDF-1.4 Tampered content")

    # Ingesting the original bytes now detects a hash conflict with the tampered disk file
    with pytest.raises(MaterialIntegrityError, match="Integrity conflict"):
        service.store_material(pdf_bytes, "integrity.pdf", "ips", db)

def test_low_density_page_detection(material_env):
    """Verifies that pages with <40 characters or <8 words are flagged as low-density (scanned slides)."""
    service, _, db = material_env

    dense_page = "This is a detailed dense syllabus page describing software engineering patterns."
    scanned_slide = "Slide 2"  # Low density (<40 chars, <8 words)

    pdf_bytes = make_pdf([dense_page, scanned_slide])
    res = service.store_material(pdf_bytes, "density_test.pdf", "ips", db)

    pages = res["pages"]
    assert len(pages) == 2
    assert pages[0]["is_low_density"] is False
    assert pages[1]["is_low_density"] is True

def test_text_and_markdown_ingestion(material_env):
    """Verifies direct ingestion of UTF-8 plain text (.txt) and Markdown (.md) notes."""
    service, mat_dir, db = material_env

    txt_content = b"Unit 1: Basic Algorithms\nUnit 2: Sorting and Searching"
    res_txt = service.store_material(txt_content, "notes.txt", "ips", db)
    assert res_txt["status"] == "created"
    assert res_txt["document"]["mime_type"] == "text/plain"
    assert res_txt["document"]["page_count"] == 1

    md_content = b"# Web Development Syllabus\n## Frontend Frameworks\n- React\n- Vue"
    res_md = service.store_material(md_content, "syllabus.md", "webdev", db)
    assert res_md["status"] == "created"
    assert res_md["document"]["mime_type"] == "text/markdown"
    assert res_md["document"]["page_count"] == 1

def test_startup_reconciliation(material_env):
    """
    Verifies startup sweep:
    - Never deletes valid DB-referenced files.
    - Cleans stale temporary files (.upload_*, .extract_*, .lock_*) older than 5 minutes.
    - Preserves fresh temporary files (< 5 minutes).
    - Cleans orphaned permanent files (> 5 minutes).
    - Preserves fresh orphaned permanent files (< 5 minutes).
    """
    service, mat_dir, db = material_env

    # 1. Valid file in DB
    pdf_bytes = make_pdf(["Valid syllabus"])
    res = service.store_material(pdf_bytes, "valid.pdf", "ips", db)
    valid_file = Path(res["canonical_path"])

    now = time.time()
    old_mtime = now - 600.0  # 10 minutes ago
    fresh_mtime = now - 30.0 # 30 seconds ago

    # Set valid file to old mtime (must NEVER be deleted)
    os.utime(valid_file, (old_mtime, old_mtime))

    # 2. Stale upload temp file (>5m)
    stale_upload = mat_dir / ".upload_stale123.tmp"
    stale_upload.write_bytes(b"temp")
    os.utime(stale_upload, (old_mtime, old_mtime))

    # 3. Fresh upload temp file (<5m)
    fresh_upload = mat_dir / ".upload_fresh123.tmp"
    fresh_upload.write_bytes(b"temp")
    os.utime(fresh_upload, (fresh_mtime, fresh_mtime))

    # 4. Stale orphan permanent file (>5m)
    stale_orphan = mat_dir / "deadbeef1234_orphan.pdf"
    stale_orphan.write_bytes(b"%PDF- orphan")
    os.utime(stale_orphan, (old_mtime, old_mtime))

    # 5. Fresh orphan permanent file (<5m)
    fresh_orphan = mat_dir / "deadbeef5678_fresh_orphan.pdf"
    fresh_orphan.write_bytes(b"%PDF- fresh orphan")
    os.utime(fresh_orphan, (fresh_mtime, fresh_mtime))

    # Run reconciliation
    stats = service.reconcile_materials_directory(db)

    assert stats["cleaned_temp"] >= 1
    assert stats["cleaned_orphans"] >= 1

    # Confirm outcomes
    assert valid_file.exists(), "Valid DB file must NEVER be deleted!"
    assert fresh_upload.exists(), "Fresh upload temp file must be preserved for in-flight requests!"
    assert fresh_orphan.exists(), "Fresh orphan within crash window must be preserved!"
    assert not stale_upload.exists(), "Stale upload temp file must be cleaned!"
    assert not stale_orphan.exists(), "Stale orphan file must be cleaned!"

def test_sanitize_filename():
    """Verifies filename sanitization prevents path traversal and special chars."""
    assert sanitize_filename("../../../etc/passwd.pdf") == "passwd.pdf"
    assert sanitize_filename("syllabus (2026) [draft]!.pdf") == "syllabus__2026___draft__.pdf"
    assert sanitize_filename("") == "document.pdf"
