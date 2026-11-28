import hashlib
import time
import tempfile
from pathlib import Path
import pytest

from app.database.connection import Database
from app.database.migrations.runner import MigrationRunner
from app.database.repositories.ocr_regions import OCRRegionRepository
from app.services.ocr_persistence import OCRPersistenceService
from app.services.ocr_review_service import OCRReviewService
from app.services.specialized_content import MathRecognitionHandler, CodeRecognitionHandler
from app.schemas.ocr import OCRDocumentResultSchema, OCRPageResultSchema, OCRLineSchema

@pytest.fixture
def disposable_db():
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test_audit.sqlite"
        db = Database(db_path)
        runner = MigrationRunner(db)
        runner.run_migrations()
        yield db
        db.close()

def seed_doc(db: Database, doc_id: str, sha256: str, subject_id: str = "ips"):
    conn = db.get_connection()
    now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    conn.execute(
        """
        INSERT INTO documents (
            id, subject_id, filename, file_path, mime_type,
            file_size_bytes, page_count, created_at
        ) VALUES (?, ?, 'math_test.pdf', '/tmp/math_test.pdf', 'application/pdf', 1024, 1, ?);
        """,
        (doc_id, subject_id, now_iso)
    )
    conn.commit()

def test_three_tier_representation_preservation(disposable_db):
    """
    Verifies that three distinct representations are strictly preserved:
    A. Raw machine OCR text: immutable original recognition.
    B. Machine-suggested interpretation: optional proposal.
    C. Student-confirmed text: explicit student action only.
    """
    sha256 = hashlib.sha256(b"math_test").hexdigest()
    doc_id = f"doc_ips_{sha256}"
    seed_doc(disposable_db, doc_id, sha256)

    # Synthetic page with a polynomial math expression
    lines = [
        OCRLineSchema(line_number=1, text="T(N) = 5N3 + 1000N2 + 20", confidence=0.88, bounding_box=[0.1, 0.8, 0.6, 0.05])
    ]
    pages = [
        OCRPageResultSchema(
            page_number=1, width=600.0, height=800.0, status="completed",
            raw_text="T(N) = 5N3 + 1000N2 + 20", line_count=1, lines=lines,
            render_time_ms=5.0, recognize_time_ms=20.0, total_page_time_ms=25.0, mean_confidence=0.88
        )
    ]
    doc_result = OCRDocumentResultSchema(
        engine="AppleVision", engine_version="3.0", os_version="Darwin",
        dpi=200, uses_language_correction=True, recognition_level="accurate",
        total_pages=1, pages_with_text=1, total_lines=1, total_duration_ms=25.0,
        peak_rss_bytes=1000000, page_level_failures=[], pages=pages
    )

    ocr_persist = OCRPersistenceService(database=disposable_db)
    ocr_persist.save_ocr_run(document_id=doc_id, ocr_result=doc_result, recorded_sha256=sha256)

    review_svc = OCRReviewService(database=disposable_db)
    page_detail = review_svc.get_page_review_detail(doc_id, 1)
    region = page_detail["regions"][0]

    # Tier A: Raw machine OCR
    assert region["raw_text"] == "T(N) = 5N3 + 1000N2 + 20"
    assert region["effective_text"] == "T(N) = 5N3 + 1000N2 + 20"  # Defaults to raw OCR when unreviewed
    assert region["review_status"] == "pending"

    # Tier B: Machine suggestion (calculated separately in specialized_analysis)
    math_info = region["specialized_analysis"].get("math")
    assert math_info is not None
    assert math_info["formatted_representation"] == "T(N) = 5N^3 + 1000N^2 + 20"
    # Verify machine suggestion has NOT altered Tier A or Tier C
    assert region["effective_text"] != math_info["formatted_representation"]

    # Tier C: Student explicit confirmation
    confirmed_text = "T(N) = 5N^3 + 1000N^2 + 20 (Verified by Student)"
    review_svc.record_correction(
        document_id=doc_id,
        region_id=region["id"],
        action="edit",
        corrected_text=confirmed_text
    )

    # Re-fetch page detail
    updated_detail = review_svc.get_page_review_detail(doc_id, 1)
    updated_reg = updated_detail["regions"][0]
    # Tier A is STILL immutable raw OCR
    assert updated_reg["raw_text"] == "T(N) = 5N3 + 1000N2 + 20"
    # Tier C is the student confirmed text
    assert updated_reg["effective_text"] == confirmed_text
    assert updated_reg["review_status"] == "edited"

def test_math_suggestion_acceptance_and_rejection(disposable_db):
    """
    Verifies student workflow when accepting vs rejecting machine suggestions.
    """
    sha256 = hashlib.sha256(b"math_accept_reject").hexdigest()
    doc_id = f"doc_ips_{sha256}"
    seed_doc(disposable_db, doc_id, sha256)

    lines = [
        OCRLineSchema(line_number=1, text="Time complexity is O(N2)", confidence=0.92, bounding_box=[0.1, 0.8, 0.5, 0.05])
    ]
    pages = [
        OCRPageResultSchema(
            page_number=1, width=600.0, height=800.0, status="completed",
            raw_text="Time complexity is O(N2)", line_count=1, lines=lines,
            render_time_ms=5.0, recognize_time_ms=20.0, total_page_time_ms=25.0, mean_confidence=0.92
        )
    ]
    doc_result = OCRDocumentResultSchema(
        engine="AppleVision", engine_version="3.0", os_version="Darwin",
        dpi=200, uses_language_correction=True, recognition_level="accurate",
        total_pages=1, pages_with_text=1, total_lines=1, total_duration_ms=25.0,
        peak_rss_bytes=1000000, page_level_failures=[], pages=pages
    )

    ocr_persist = OCRPersistenceService(database=disposable_db)
    ocr_persist.save_ocr_run(document_id=doc_id, ocr_result=doc_result, recorded_sha256=sha256)
    review_svc = OCRReviewService(database=disposable_db)

    page_detail = review_svc.get_page_review_detail(doc_id, 1)
    reg_id = page_detail["regions"][0]["id"]

    # Student REJECTS suggestion and accepts verbatim raw OCR
    review_svc.record_correction(
        document_id=doc_id,
        region_id=reg_id,
        action="accept",
        notes="Rejecting LaTeX formatting proposal; raw notation preferred"
    )

    detail_after_accept = review_svc.get_page_review_detail(doc_id, 1)
    reg_accepted = detail_after_accept["regions"][0]
    assert reg_accepted["review_status"] == "accepted"
    assert reg_accepted["effective_text"] == "Time complexity is O(N2)"
    assert reg_accepted["raw_text"] == "Time complexity is O(N2)"

    # Now student changes mind and ACCEPTS formatted suggestion via edit action
    suggested = "Time complexity is O(N^2)"
    review_svc.record_correction(
        document_id=doc_id,
        region_id=reg_id,
        action="edit",
        corrected_text=suggested,
        notes="Accepted exponent format O(N^2)"
    )

    detail_after_edit = review_svc.get_page_review_detail(doc_id, 1)
    reg_edited = detail_after_edit["regions"][0]
    assert reg_edited["review_status"] == "edited"
    assert reg_edited["effective_text"] == "Time complexity is O(N^2)"
    assert reg_edited["raw_text"] == "Time complexity is O(N2)"

def test_multiple_corrections_audit_history(disposable_db):
    """
    Verifies that multiple student corrections maintain their full audit history
    and do not cause duplicate region records in query results.
    """
    sha256 = hashlib.sha256(b"history_test").hexdigest()
    doc_id = f"doc_ips_{sha256}"
    seed_doc(disposable_db, doc_id, sha256)

    lines = [
        OCRLineSchema(line_number=1, text="int x = 10", confidence=0.85, bounding_box=[0.1, 0.8, 0.3, 0.05])
    ]
    pages = [
        OCRPageResultSchema(
            page_number=1, width=600.0, height=800.0, status="completed",
            raw_text="int x = 10", line_count=1, lines=lines,
            render_time_ms=5.0, recognize_time_ms=20.0, total_page_time_ms=25.0, mean_confidence=0.85
        )
    ]
    doc_result = OCRDocumentResultSchema(
        engine="AppleVision", engine_version="3.0", os_version="Darwin",
        dpi=200, uses_language_correction=True, recognition_level="accurate",
        total_pages=1, pages_with_text=1, total_lines=1, total_duration_ms=25.0,
        peak_rss_bytes=1000000, page_level_failures=[], pages=pages
    )

    ocr_persist = OCRPersistenceService(database=disposable_db)
    ocr_persist.save_ocr_run(document_id=doc_id, ocr_result=doc_result, recorded_sha256=sha256)
    review_svc = OCRReviewService(database=disposable_db)

    page_detail = review_svc.get_page_review_detail(doc_id, 1)
    assert len(page_detail["regions"]) == 1
    reg_id = page_detail["regions"][0]["id"]

    # Action 1: Accept
    review_svc.record_correction(document_id=doc_id, region_id=reg_id, action="accept")
    # Action 2: Edit
    review_svc.record_correction(document_id=doc_id, region_id=reg_id, action="edit", corrected_text="int x = 10;")
    # Action 3: Mark unreadable
    review_svc.record_correction(document_id=doc_id, region_id=reg_id, action="mark_unreadable")
    # Action 4: Edit again
    review_svc.record_correction(document_id=doc_id, region_id=reg_id, action="edit", corrected_text="final int x = 10;")

    # Verify query returns EXACTLY 1 region row (no duplicate joins)
    updated_page = review_svc.get_page_review_detail(doc_id, 1)
    assert len(updated_page["regions"]) == 1
    assert updated_page["regions"][0]["effective_text"] == "final int x = 10;"
    assert updated_page["regions"][0]["review_status"] == "edited"

    # Verify complete chronological audit history
    history = review_svc.get_region_history(reg_id)
    assert len(history) == 4
    assert [h["action"] for h in history] == ["accept", "edit", "mark_unreadable", "edit"]
    assert history[1]["corrected_text"] == "int x = 10;"
    assert history[2]["corrected_text"] == "[UNREADABLE]"
    assert history[3]["corrected_text"] == "final int x = 10;"

def test_corrections_survive_application_reload(disposable_db):
    """
    Verifies that corrections persist safely on disk and survive connection reloads.
    """
    db_path = disposable_db._db_path
    sha256 = hashlib.sha256(b"reload_test").hexdigest()
    doc_id = f"doc_ips_{sha256}"
    seed_doc(disposable_db, doc_id, sha256)

    lines = [
        OCRLineSchema(line_number=1, text="def foo():", confidence=0.9, bounding_box=[0.1, 0.8, 0.3, 0.05])
    ]
    pages = [
        OCRPageResultSchema(
            page_number=1, width=600.0, height=800.0, status="completed",
            raw_text="def foo():", line_count=1, lines=lines,
            render_time_ms=5.0, recognize_time_ms=20.0, total_page_time_ms=25.0, mean_confidence=0.9
        )
    ]
    doc_result = OCRDocumentResultSchema(
        engine="AppleVision", engine_version="3.0", os_version="Darwin",
        dpi=200, uses_language_correction=True, recognition_level="accurate",
        total_pages=1, pages_with_text=1, total_lines=1, total_duration_ms=25.0,
        peak_rss_bytes=1000000, page_level_failures=[], pages=pages
    )

    ocr_persist = OCRPersistenceService(database=disposable_db)
    ocr_persist.save_ocr_run(document_id=doc_id, ocr_result=doc_result, recorded_sha256=sha256)
    review_svc = OCRReviewService(database=disposable_db)

    page_detail = review_svc.get_page_review_detail(doc_id, 1)
    reg_id = page_detail["regions"][0]["id"]
    review_svc.record_correction(document_id=doc_id, region_id=reg_id, action="edit", corrected_text="def foo() -> None:")

    # SIMULATE APP RELOAD: close connection and create fresh database object
    disposable_db.close()

    reloaded_db = Database(db_path=db_path)
    reloaded_svc = OCRReviewService(database=reloaded_db)

    reloaded_page = reloaded_svc.get_page_review_detail(doc_id, 1)
    assert len(reloaded_page["regions"]) == 1
    assert reloaded_page["regions"][0]["effective_text"] == "def foo() -> None:"
    assert reloaded_page["regions"][0]["raw_text"] == "def foo():"

    reloaded_db.close()

def test_unreadable_and_misclassified_region_handling_in_syllabus(disposable_db):
    """
    Verifies that unreadable regions are omitted from syllabus extraction chunks,
    and misclassified regions have their effective classification updated.
    """
    sha256 = hashlib.sha256(b"syllabus_unreadable_test").hexdigest()
    doc_id = f"doc_ips_{sha256}"
    seed_doc(disposable_db, doc_id, sha256)

    lines = [
        OCRLineSchema(line_number=1, text="Unit 1: Data Structures", confidence=0.95, bounding_box=[0.1, 0.9, 0.6, 0.05]),
        OCRLineSchema(line_number=2, text="Garbled noise ###!!!@@", confidence=0.40, bounding_box=[0.1, 0.5, 0.5, 0.05]),
        OCRLineSchema(line_number=3, text="Chapter 1: Arrays", confidence=0.94, bounding_box=[0.1, 0.3, 0.5, 0.05]),
    ]
    pages = [
        OCRPageResultSchema(
            page_number=1, width=600.0, height=800.0, status="completed",
            raw_text="Unit 1: Data Structures\nGarbled noise ###!!!@@\nChapter 1: Arrays", line_count=3, lines=lines,
            render_time_ms=5.0, recognize_time_ms=20.0, total_page_time_ms=25.0, mean_confidence=0.76
        )
    ]
    doc_result = OCRDocumentResultSchema(
        engine="AppleVision", engine_version="3.0", os_version="Darwin",
        dpi=200, uses_language_correction=True, recognition_level="accurate",
        total_pages=1, pages_with_text=1, total_lines=3, total_duration_ms=25.0,
        peak_rss_bytes=1000000, page_level_failures=[], pages=pages
    )

    ocr_persist = OCRPersistenceService(database=disposable_db)
    ocr_persist.save_ocr_run(document_id=doc_id, ocr_result=doc_result, recorded_sha256=sha256)
    review_svc = OCRReviewService(database=disposable_db)

    page_detail = review_svc.get_page_review_detail(doc_id, 1)
    regions = page_detail["regions"]

    # Mark the middle garbled region as unreadable
    garbled_reg = next(r for r in regions if "Garbled" in r["raw_text"])
    review_svc.record_correction(
        document_id=doc_id,
        region_id=garbled_reg["id"],
        action="mark_unreadable"
    )

    # Reclassify the first region
    u1_reg = next(r for r in regions if "Unit 1" in r["raw_text"])
    review_svc.record_correction(
        document_id=doc_id,
        region_id=u1_reg["id"],
        action="mark_incorrect_classification",
        corrected_classification="printed_text"
    )

    # Verify effective chunks for syllabus
    chunks = review_svc.get_effective_chunks_for_document(doc_id)
    assert len(chunks) == 1
    content = chunks[0]["content"]

    # "[UNREADABLE]" should be excluded from chunks
    assert "Unit 1: Data Structures" in content
    assert "Chapter 1: Arrays" in content
    assert "Garbled noise" not in content
    assert "[UNREADABLE]" not in content

def test_unconfirmed_suggestions_never_used_in_syllabus(disposable_db):
    """
    Verifies that unconfirmed suggestions (math or code) are NEVER fed to syllabus extraction.
    If student takes no action, verbatim raw OCR is used.
    """
    sha256 = hashlib.sha256(b"unconfirmed_test").hexdigest()
    doc_id = f"doc_ips_{sha256}"
    seed_doc(disposable_db, doc_id, sha256)

    raw_math = "Topic: Performance with 5N3 Operations"
    lines = [
        OCRLineSchema(line_number=1, text=raw_math, confidence=0.85, bounding_box=[0.1, 0.8, 0.7, 0.05])
    ]
    pages = [
        OCRPageResultSchema(
            page_number=1, width=600.0, height=800.0, status="completed",
            raw_text=raw_math, line_count=1, lines=lines,
            render_time_ms=5.0, recognize_time_ms=20.0, total_page_time_ms=25.0, mean_confidence=0.85
        )
    ]
    doc_result = OCRDocumentResultSchema(
        engine="AppleVision", engine_version="3.0", os_version="Darwin",
        dpi=200, uses_language_correction=True, recognition_level="accurate",
        total_pages=1, pages_with_text=1, total_lines=1, total_duration_ms=25.0,
        peak_rss_bytes=1000000, page_level_failures=[], pages=pages
    )

    ocr_persist = OCRPersistenceService(database=disposable_db)
    ocr_persist.save_ocr_run(document_id=doc_id, ocr_result=doc_result, recorded_sha256=sha256)
    review_svc = OCRReviewService(database=disposable_db)

    # Confirm that math handler would suggest 5N^3
    analysis = MathRecognitionHandler.analyze_math_region(raw_math)
    assert analysis["formatted_representation"] == "Topic: Performance with 5N^3 Operations"

    # But student took NO review action
    chunks = review_svc.get_effective_chunks_for_document(doc_id)
    assert len(chunks) == 1
    # Raw OCR text must be used, NOT the unconfirmed suggestion
    assert chunks[0]["content"] == "Topic: Performance with 5N3 Operations"
    assert "5N^3" not in chunks[0]["content"]
