import hashlib
import sqlite3
import tempfile
import time
from pathlib import Path
import pytest

from app.database.connection import Database
from app.database.migrations.runner import MigrationRunner
from app.services.ocr_persistence import (
    OCRPersistenceService,
    OCRStorageUnavailableError,
    OCRDocumentNotFoundError,
    OCRDocumentHashMismatchError
)
from app.services.ocr_review_service import OCRReviewService
from app.schemas.ocr import OCRDocumentResultSchema, OCRPageResultSchema, OCRLineSchema

@pytest.fixture
def disposable_db_006():
    """Provides an isolated SQLite database with migrations 001 through 006 applied."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test_migration_006.sqlite"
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
        ) VALUES (?, ?, 'audit_test.pdf', '/tmp/audit_test.pdf', 'application/pdf', 1024, 1, ?);
        """,
        (doc_id, subject_id, now_iso)
    )
    conn.commit()

def test_material_ocr_regions_immutability_triggers(disposable_db_006):
    """
    Verifies that Migration 006 triggers forbid DELETE and unauthorized UPDATE
    on material_ocr_regions (only review_status is permitted to update).
    """
    conn = disposable_db_006.get_connection()
    sha256 = hashlib.sha256(b"region_trigger_test").hexdigest()
    doc_id = f"doc_ips_{sha256}"
    seed_doc(disposable_db_006, doc_id, sha256)

    # Insert valid run and region
    run_id = "run_immut_001"
    reg_id = "reg_immut_001"
    now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    conn.execute(
        """
        INSERT INTO material_ocr_runs (
            id, document_id, source_document_sha256, engine, engine_version,
            os_version, dpi, recognition_level, status, total_pages, pages_with_text,
            total_lines, duration_ms, peak_rss_bytes, created_at, started_at, completed_at
        ) VALUES (?, ?, ?, 'AppleVision', '3.0', 'Darwin', 200, 'accurate', 'in_progress', 1, 1, 1, 10.0, 1000, ?, ?, ?);
        """,
        (run_id, doc_id, sha256, now_iso, now_iso, now_iso)
    )

    conn.execute(
        """
        INSERT INTO material_ocr_regions (
            id, ocr_run_id, page_number, region_index, primary_type,
            box_x, box_y, box_width, box_height, raw_text, line_count,
            review_status, created_at
        ) VALUES (?, ?, 1, 1, 'printed_text', 0.1, 0.2, 0.5, 0.1, 'Original Raw Text', 1, 'pending', ?);
        """,
        (reg_id, run_id, now_iso)
    )
    conn.execute("UPDATE material_ocr_runs SET status = 'completed' WHERE id = ?;", (run_id,))
    conn.commit()

    # 1. DELETE must be forbidden by trigger
    with pytest.raises((sqlite3.IntegrityError, sqlite3.OperationalError), match="material_ocr_regions is strictly append-only: DELETE operations are forbidden"):
        conn.execute("DELETE FROM material_ocr_regions WHERE id = ?;", (reg_id,))

    # 2. UPDATE on raw_text must be forbidden by trigger
    with pytest.raises((sqlite3.IntegrityError, sqlite3.OperationalError), match="raw recognition and geometric data is immutable"):
        conn.execute("UPDATE material_ocr_regions SET raw_text = 'Tampered Text' WHERE id = ?;", (reg_id,))

    # 3. UPDATE on bounding box coordinates must be forbidden by trigger
    with pytest.raises((sqlite3.IntegrityError, sqlite3.OperationalError), match="raw recognition and geometric data is immutable"):
        conn.execute("UPDATE material_ocr_regions SET box_x = 0.5 WHERE id = ?;", (reg_id,))

    # 4. UPDATE on review_status ONLY must be permitted
    conn.execute("UPDATE material_ocr_regions SET review_status = 'accepted' WHERE id = ?;", (reg_id,))
    conn.commit()

    status = conn.execute("SELECT review_status, raw_text FROM material_ocr_regions WHERE id = ?;", (reg_id,)).fetchone()
    assert status["review_status"] == "accepted"
    assert status["raw_text"] == "Original Raw Text"

def test_material_ocr_corrections_immutability_triggers(disposable_db_006):
    """
    Verifies that Migration 006 triggers forbid both UPDATE and DELETE
    on material_ocr_corrections (strictly append-only audit trail).
    """
    conn = disposable_db_006.get_connection()
    sha256 = hashlib.sha256(b"correction_trigger_test").hexdigest()
    doc_id = f"doc_ips_{sha256}"
    seed_doc(disposable_db_006, doc_id, sha256)

    run_id = "run_corr_001"
    reg_id = "reg_corr_001"
    corr_id = "corr_test_001"
    now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    conn.execute(
        """
        INSERT INTO material_ocr_runs (
            id, document_id, source_document_sha256, engine, engine_version,
            os_version, dpi, recognition_level, status, total_pages, pages_with_text,
            total_lines, duration_ms, peak_rss_bytes, created_at, started_at, completed_at
        ) VALUES (?, ?, ?, 'AppleVision', '3.0', 'Darwin', 200, 'accurate', 'in_progress', 1, 1, 1, 10.0, 1000, ?, ?, ?);
        """,
        (run_id, doc_id, sha256, now_iso, now_iso, now_iso)
    )

    conn.execute(
        """
        INSERT INTO material_ocr_regions (
            id, ocr_run_id, page_number, region_index, primary_type,
            box_x, box_y, box_width, box_height, raw_text, line_count,
            review_status, created_at
        ) VALUES (?, ?, 1, 1, 'code', 0.1, 0.2, 0.5, 0.1, 'statie int x', 1, 'pending', ?);
        """,
        (reg_id, run_id, now_iso)
    )

    conn.execute("UPDATE material_ocr_runs SET status = 'completed' WHERE id = ?;", (run_id,))

    conn.execute(
        """
        INSERT INTO material_ocr_corrections (
            id, region_id, ocr_run_id, page_number, action, original_text,
            corrected_text, original_classification, created_at, updated_at
        ) VALUES (?, ?, ?, 1, 'edit', 'statie int x', 'static int x', 'code', ?, ?);
        """,
        (corr_id, reg_id, run_id, now_iso, now_iso)
    )
    conn.commit()

    # 1. UPDATE on material_ocr_corrections must fail
    with pytest.raises((sqlite3.IntegrityError, sqlite3.OperationalError), match="material_ocr_corrections is strictly append-only: UPDATE operations are forbidden"):
        conn.execute("UPDATE material_ocr_corrections SET corrected_text = 'tampered' WHERE id = ?;", (corr_id,))

    # 2. DELETE on material_ocr_corrections must fail
    with pytest.raises((sqlite3.IntegrityError, sqlite3.OperationalError), match="material_ocr_corrections is strictly append-only: DELETE operations are forbidden"):
        conn.execute("DELETE FROM material_ocr_corrections WHERE id = ?;", (corr_id,))

def test_bounding_box_constraints_enforced(disposable_db_006):
    """
    Verifies database CHECK constraints on bounding boxes for regions.
    """
    conn = disposable_db_006.get_connection()
    sha256 = hashlib.sha256(b"bbox_test").hexdigest()
    doc_id = f"doc_ips_{sha256}"
    seed_doc(disposable_db_006, doc_id, sha256)

    run_id = "run_bbox_001"
    now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    conn.execute(
        """
        INSERT INTO material_ocr_runs (
            id, document_id, source_document_sha256, engine, engine_version,
            os_version, dpi, recognition_level, status, total_pages, pages_with_text,
            total_lines, duration_ms, peak_rss_bytes, created_at, started_at, completed_at
        ) VALUES (?, ?, ?, 'AppleVision', '3.0', 'Darwin', 200, 'accurate', 'in_progress', 1, 1, 1, 10.0, 1000, ?, ?, ?);
        """,
        (run_id, doc_id, sha256, now_iso, now_iso, now_iso)
    )

    # Negative coordinate
    with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint failed"):
        conn.execute(
            """
            INSERT INTO material_ocr_regions (
                id, ocr_run_id, page_number, region_index, primary_type,
                box_x, box_y, box_width, box_height, created_at
            ) VALUES ('r_neg', ?, 1, 1, 'printed_text', -0.1, 0.2, 0.5, 0.1, ?);
            """,
            (run_id, now_iso)
        )

    # Overflowing box_x + box_width > 1.0001
    with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint failed"):
        conn.execute(
            """
            INSERT INTO material_ocr_regions (
                id, ocr_run_id, page_number, region_index, primary_type,
                box_x, box_y, box_width, box_height, created_at
            ) VALUES ('r_over', ?, 1, 1, 'printed_text', 0.8, 0.2, 0.5, 0.1, ?);
            """,
            (run_id, now_iso)
        )

def test_partial_and_failed_runs_not_mistaken_for_completed(disposable_db_006):
    """
    Verifies that a run with status='partial' or 'failed' is accurately represented
    and not mistaken for a completed run.
    """
    conn = disposable_db_006.get_connection()
    sha256 = hashlib.sha256(b"partial_test").hexdigest()
    doc_id = f"doc_ips_{sha256}"
    seed_doc(disposable_db_006, doc_id, sha256)

    now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    run_id = "run_partial_001"

    conn.execute(
        """
        INSERT INTO material_ocr_runs (
            id, document_id, source_document_sha256, engine, engine_version,
            os_version, dpi, recognition_level, status, total_pages, pages_with_text,
            total_lines, duration_ms, peak_rss_bytes, created_at, started_at, completed_at, error_message
        ) VALUES (?, ?, ?, 'AppleVision', '3.0', 'Darwin', 200, 'accurate', 'partial', 5, 2, 20, 50.0, 1000, ?, ?, ?, 'Process cancelled at page 3');
        """,
        (run_id, doc_id, sha256, now_iso, now_iso, now_iso)
    )
    conn.commit()

    review_svc = OCRReviewService(database=disposable_db_006)
    summary = review_svc.get_document_review_summary(doc_id)
    assert summary["has_ocr_run"] is True
    assert summary["latest_run"]["status"] == "partial"
    assert summary["latest_run"]["error_message"] == "Process cancelled at page 3"
    assert summary["latest_run"]["status"] != "completed"
