import sqlite3
import time
import hashlib
import tempfile
from pathlib import Path
import pytest

from app.database.connection import Database
from app.database.migrations.runner import MigrationRunner

@pytest.fixture
def disposable_db():
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test_protection.sqlite"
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
        ) VALUES (?, ?, 'protect_test.pdf', '/tmp/protect_test.pdf', 'application/pdf', 1024, 1, ?);
        """,
        (doc_id, subject_id, now_iso)
    )
    conn.commit()

def test_cannot_insert_pages_after_run_completed(disposable_db):
    """
    Proves that once an OCR run transitions to 'completed', no additional
    material_ocr_pages records can be inserted at the database trigger level.
    """
    conn = disposable_db.get_connection()
    sha256 = hashlib.sha256(b"page_prot_test").hexdigest()
    doc_id = f"doc_ips_{sha256}"
    seed_doc(disposable_db, doc_id, sha256)

    run_id = "run_comp_pages_001"
    now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    # Create run in 'in_progress' state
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

    # Insert page 1 while in_progress (must succeed)
    conn.execute(
        """
        INSERT INTO material_ocr_pages (id, ocr_run_id, page_number, width, height, status, raw_text, line_count)
        VALUES ('pg_legit_1', ?, 1, 600.0, 800.0, 'completed', 'hello', 1);
        """,
        (run_id,)
    )

    # Transition run to 'completed'
    conn.execute("UPDATE material_ocr_runs SET status = 'completed' WHERE id = ?;", (run_id,))
    conn.commit()

    # Attempt to insert an additional page into the completed run (must be aborted by trigger)
    with pytest.raises((sqlite3.IntegrityError, sqlite3.OperationalError), match="Cannot insert OCR page: associated OCR run is already completed and immutable"):
        conn.execute(
            """
            INSERT INTO material_ocr_pages (id, ocr_run_id, page_number, width, height, status, raw_text, line_count)
            VALUES ('pg_rogue_2', ?, 2, 600.0, 800.0, 'completed', 'rogue', 1);
            """,
            (run_id,)
        )

def test_cannot_insert_lines_after_run_completed(disposable_db):
    """
    Proves that once an OCR run is 'completed', no additional
    material_ocr_lines records can be inserted for its pages.
    """
    conn = disposable_db.get_connection()
    sha256 = hashlib.sha256(b"line_prot_test").hexdigest()
    doc_id = f"doc_ips_{sha256}"
    seed_doc(disposable_db, doc_id, sha256)

    run_id = "run_comp_lines_001"
    page_id = "pg_comp_lines_001"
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
        INSERT INTO material_ocr_pages (id, ocr_run_id, page_number, width, height, status, raw_text, line_count)
        VALUES (?, ?, 1, 600.0, 800.0, 'completed', 'hello', 1);
        """,
        (page_id, run_id)
    )

    # Insert legitimate line 1 while in_progress
    conn.execute(
        """
        INSERT INTO material_ocr_lines (id, ocr_page_id, line_number, text, confidence, box_x, box_y, box_width, box_height)
        VALUES ('ln_legit_1', ?, 1, 'hello', 0.95, 0.1, 0.2, 0.5, 0.05);
        """,
        (page_id,)
    )

    # Finalize run to 'completed'
    conn.execute("UPDATE material_ocr_runs SET status = 'completed' WHERE id = ?;", (run_id,))
    conn.commit()

    # Attempt to insert an additional line into the page of the completed run
    with pytest.raises((sqlite3.IntegrityError, sqlite3.OperationalError), match="Cannot insert OCR line: associated OCR run is already completed and immutable"):
        conn.execute(
            """
            INSERT INTO material_ocr_lines (id, ocr_page_id, line_number, text, confidence, box_x, box_y, box_width, box_height)
            VALUES ('ln_rogue_2', ?, 2, 'rogue line', 0.95, 0.1, 0.3, 0.5, 0.05);
            """,
            (page_id,)
        )

def test_cannot_insert_regions_after_run_completed(disposable_db):
    """
    Proves that once an OCR run is 'completed', no additional
    material_ocr_regions records can be inserted for that run.
    """
    conn = disposable_db.get_connection()
    sha256 = hashlib.sha256(b"region_prot_test").hexdigest()
    doc_id = f"doc_ips_{sha256}"
    seed_doc(disposable_db, doc_id, sha256)

    run_id = "run_comp_reg_001"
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

    # Insert legitimate region 1 while in_progress
    conn.execute(
        """
        INSERT INTO material_ocr_regions (
            id, ocr_run_id, page_number, region_index, primary_type,
            box_x, box_y, box_width, box_height, raw_text, line_count, review_status, created_at
        ) VALUES ('reg_legit_1', ?, 1, 1, 'printed_text', 0.1, 0.2, 0.5, 0.1, 'legit', 1, 'pending', ?);
        """,
        (run_id, now_iso)
    )

    # Finalize run to 'completed'
    conn.execute("UPDATE material_ocr_runs SET status = 'completed' WHERE id = ?;", (run_id,))
    conn.commit()

    # Attempt to insert an additional region after run completion
    with pytest.raises((sqlite3.IntegrityError, sqlite3.OperationalError), match="Cannot insert OCR region: associated OCR run is already completed and immutable"):
        conn.execute(
            """
            INSERT INTO material_ocr_regions (
                id, ocr_run_id, page_number, region_index, primary_type,
                box_x, box_y, box_width, box_height, raw_text, line_count, review_status, created_at
            ) VALUES ('reg_rogue_2', ?, 1, 2, 'code', 0.1, 0.4, 0.5, 0.1, 'rogue', 1, 'pending', ?);
            """,
            (run_id, now_iso)
        )

def test_cannot_insert_into_failed_or_partial_runs(disposable_db):
    """
    Proves that 'failed' and 'partial' runs are also finalized and forbid
    subsequent insertions of pages, lines, or regions.
    """
    conn = disposable_db.get_connection()
    sha256 = hashlib.sha256(b"failed_partial_prot_test").hexdigest()
    doc_id = f"doc_ips_{sha256}"
    seed_doc(disposable_db, doc_id, sha256)

    run_failed = "run_fin_failed_001"
    run_partial = "run_fin_partial_001"
    now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    conn.execute(
        """
        INSERT INTO material_ocr_runs (
            id, document_id, source_document_sha256, engine, engine_version,
            os_version, dpi, recognition_level, status, total_pages, pages_with_text,
            total_lines, duration_ms, peak_rss_bytes, created_at, started_at, completed_at
        ) VALUES
        (?, ?, ?, 'AppleVision', '3.0', 'Darwin', 200, 'accurate', 'failed', 1, 0, 0, 10.0, 1000, ?, ?, ?),
        (?, ?, ?, 'AppleVision', '3.0', 'Darwin', 200, 'accurate', 'partial', 1, 1, 1, 10.0, 1000, ?, ?, ?);
        """,
        (run_failed, doc_id, sha256, now_iso, now_iso, now_iso,
         run_partial, doc_id, sha256, now_iso, now_iso, now_iso)
    )
    conn.commit()

    # Attempt page insert into failed run
    with pytest.raises((sqlite3.IntegrityError, sqlite3.OperationalError), match="Cannot insert OCR page: associated OCR run is already completed and immutable"):
        conn.execute(
            """
            INSERT INTO material_ocr_pages (id, ocr_run_id, page_number, width, height, status)
            VALUES ('pg_fail_1', ?, 1, 600.0, 800.0, 'error');
            """,
            (run_failed,)
        )

    # Attempt region insert into partial run
    with pytest.raises((sqlite3.IntegrityError, sqlite3.OperationalError), match="Cannot insert OCR region: associated OCR run is already completed and immutable"):
        conn.execute(
            """
            INSERT INTO material_ocr_regions (
                id, ocr_run_id, page_number, region_index, primary_type,
                box_x, box_y, box_width, box_height, raw_text, line_count, review_status, created_at
            ) VALUES ('reg_part_1', ?, 1, 1, 'printed_text', 0.1, 0.2, 0.5, 0.1, 'text', 1, 'pending', ?);
            """,
            (run_partial, now_iso)
        )

def test_completed_run_update_and_delete_rejected(disposable_db):
    """
    Proves that completed runs cannot be modified or deleted directly in SQLite.
    """
    conn = disposable_db.get_connection()
    sha256 = hashlib.sha256(b"upd_del_test").hexdigest()
    doc_id = f"doc_ips_{sha256}"
    seed_doc(disposable_db, doc_id, sha256)

    run_id = "run_upd_del_001"
    now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    conn.execute(
        """
        INSERT INTO material_ocr_runs (
            id, document_id, source_document_sha256, engine, engine_version,
            os_version, dpi, recognition_level, status, total_pages, pages_with_text,
            total_lines, duration_ms, peak_rss_bytes, created_at, started_at, completed_at
        ) VALUES (?, ?, ?, 'AppleVision', '3.0', 'Darwin', 200, 'accurate', 'completed', 1, 1, 1, 10.0, 1000, ?, ?, ?);
        """,
        (run_id, doc_id, sha256, now_iso, now_iso, now_iso)
    )
    conn.commit()

    # Attempt UPDATE status on completed run
    with pytest.raises((sqlite3.IntegrityError, sqlite3.OperationalError), match="material_ocr_runs is strictly append-only: UPDATE operations are forbidden"):
        conn.execute("UPDATE material_ocr_runs SET status = 'failed' WHERE id = ?;", (run_id,))

    # Attempt DELETE on completed run
    with pytest.raises((sqlite3.IntegrityError, sqlite3.OperationalError), match="material_ocr_runs is strictly append-only: DELETE operations are forbidden"):
        conn.execute("DELETE FROM material_ocr_runs WHERE id = ?;", (run_id,))

