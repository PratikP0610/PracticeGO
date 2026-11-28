import hashlib
import os
import shutil
import sqlite3
import tempfile
import time
from pathlib import Path
import pytest
import pypdf
from fastapi.testclient import TestClient

from app.config import settings
from app.database.connection import Database
from app.database.migrations.runner import MigrationRunner, split_sql_script
from app.database.repositories.documents import DocumentsRepository
from app.database.services.backup import BackupService
from app.services.vision_ocr import VisionOCRService
from app.services.ocr_persistence import (
    OCRPersistenceService,
    OCRPersistenceError,
    OCRStorageUnavailableError,
    OCRDocumentNotFoundError,
    OCRDocumentHashMismatchError,
    OCRInvalidCoordinatesError,
    OCRInvalidConfidenceError,
    OCRInvalidPageDimensionsError,
    OCRDuplicatePageError,
    OCREmptyRunError,
    OCRDataConsistencyError
)
from app.schemas.ocr import (
    OCRDocumentResultSchema,
    OCRPageResultSchema,
    OCRLineSchema
)

def create_synthetic_pdf(file_path: Path, pages: int = 2) -> tuple[Path, str]:
    """Generates a blank PDF file and returns its path and SHA-256 hash."""
    writer = pypdf.PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=400, height=400)
    with open(file_path, "wb") as f:
        writer.write(f)
    content = file_path.read_bytes()
    sha256 = hashlib.sha256(content).hexdigest()
    return file_path, sha256

def seed_test_document(db: Database, subject_id: str, filename: str, sha256: str, file_path: Path, page_count: int = 2) -> str:
    """Inserts a valid document record into documents table for foreign key satisfaction."""
    doc_id = f"doc_{subject_id}_{sha256}"
    conn = db.get_connection()
    now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    conn.execute(
        """
        INSERT INTO documents (
            id, subject_id, filename, file_path, mime_type,
            file_size_bytes, page_count, created_at
        ) VALUES (?, ?, ?, ?, 'application/pdf', ?, ?, ?);
        """,
        (doc_id, subject_id, filename, str(file_path), file_path.stat().st_size, page_count, now_iso)
    )
    conn.commit()
    return doc_id

# ============================================================================
# 1. Disposable Database Migration 005 Safety & Rollback Verification
# ============================================================================

def test_migration_005_lifecycle_on_disposable_db(tmp_path: Path):
    """
    Verifies Migration 005 lifecycle against a disposable copy of the production database:
    1. Copies production database to an isolated temporary file.
    2. Validates pre-migration baseline (6 topics, 4 subtopics, 10 attempts).
    3. Runs MigrationRunner to apply Migration 005.
    4. Verifies material_ocr_runs, material_ocr_pages, and material_ocr_lines tables exist.
    5. Confirms PRAGMA foreign_key_check and integrity_check pass with zero errors.
    6. Verifies baseline topics, subtopics, attempts remain completely unmutated.
    7. Tests complete rollback of Migration 005 (including triggers) and subsequent re-application.
    """
    # Use preserved Migration 004 baseline backup for true isolated disposable DB testing
    backup_path = Path(os.path.expanduser("~/Library/Application Support/PracticeGO/backups/practicego_20261105_102421.sqlite"))
    assert backup_path.exists(), "Migration 004 baseline backup must exist"

    clone_path = tmp_path / "disposable_prod_clone.sqlite"
    shutil.copyfile(backup_path, clone_path)

    disposable_db = Database(db_path=clone_path)
    conn = disposable_db.get_connection()

    # Verify baseline on clone
    baseline_topics = conn.execute("SELECT COUNT(*) FROM topics;").fetchone()[0]
    baseline_subtopics = conn.execute("SELECT COUNT(*) FROM subtopics;").fetchone()[0]
    baseline_attempts = conn.execute("SELECT COUNT(*) FROM attempts;").fetchone()[0]
    assert baseline_topics == 6
    assert baseline_subtopics == 4
    assert baseline_attempts == 10

    # Apply migration 005
    runner = MigrationRunner(disposable_db)
    applied = runner.run_migrations(target_version=5)
    assert 5 in applied, "Migration 005 must be applied"

    # Verify new tables exist
    table_names = [
        r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'material_ocr_%';"
        ).fetchall()
    ]
    assert "material_ocr_runs" in table_names
    assert "material_ocr_pages" in table_names
    assert "material_ocr_lines" in table_names

    # Verify triggers exist
    triggers = [
        r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'trg_prevent_ocr_%';"
        ).fetchall()
    ]
    assert len(triggers) == 9

    # Verify integrity and foreign keys
    assert conn.execute("PRAGMA integrity_check;").fetchone()[0] == "ok"
    assert conn.execute("PRAGMA foreign_key_check;").fetchall() == []

    # Verify baseline data remains completely intact
    assert conn.execute("SELECT COUNT(*) FROM topics;").fetchone()[0] == baseline_topics
    assert conn.execute("SELECT COUNT(*) FROM subtopics;").fetchone()[0] == baseline_subtopics
    assert conn.execute("SELECT COUNT(*) FROM attempts;").fetchone()[0] == baseline_attempts

    # Test Rollback of Migration 005 (dropping triggers and tables)
    rollback_sql = """
    DROP TRIGGER IF EXISTS trg_prevent_ocr_lines_delete;
    DROP TRIGGER IF EXISTS trg_prevent_ocr_lines_update;
    DROP TRIGGER IF EXISTS trg_prevent_ocr_lines_insert_on_completed_run;
    DROP TRIGGER IF EXISTS trg_prevent_ocr_pages_delete;
    DROP TRIGGER IF EXISTS trg_prevent_ocr_pages_update;
    DROP TRIGGER IF EXISTS trg_prevent_ocr_pages_insert_on_completed_run;
    DROP TRIGGER IF EXISTS trg_prevent_ocr_runs_delete;
    DROP TRIGGER IF EXISTS trg_prevent_ocr_runs_update;
    DROP TRIGGER IF EXISTS trg_prevent_ocr_runs_metadata_update;

    DROP INDEX IF EXISTS idx_ocr_lines_page_line;
    DROP INDEX IF EXISTS idx_ocr_lines_page_id;
    DROP TABLE IF EXISTS material_ocr_lines;

    DROP INDEX IF EXISTS idx_ocr_pages_run_page;
    DROP INDEX IF EXISTS idx_ocr_pages_run_id;
    DROP TABLE IF EXISTS material_ocr_pages;

    DROP INDEX IF EXISTS idx_ocr_runs_status;
    DROP INDEX IF EXISTS idx_ocr_runs_created_at;
    DROP INDEX IF EXISTS idx_ocr_runs_document_id;
    DROP TABLE IF EXISTS material_ocr_runs;

    DELETE FROM schema_migrations WHERE version = 5;
    """
    conn.execute("BEGIN IMMEDIATE;")
    for stmt in split_sql_script(rollback_sql):
        conn.execute(stmt)
    conn.commit()

    # Verify tables dropped and integrity maintained
    reverted_tables = [
        r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'material_ocr_%';"
        ).fetchall()
    ]
    assert reverted_tables == []
    assert conn.execute("PRAGMA integrity_check;").fetchone()[0] == "ok"
    assert conn.execute("SELECT COUNT(*) FROM topics;").fetchone()[0] == baseline_topics

    # Re-apply migration 005
    reapplied = runner.run_migrations(target_version=5)
    assert 5 in reapplied
    assert conn.execute("PRAGMA integrity_check;").fetchone()[0] == "ok"

    disposable_db.close()

def test_migration_005_atomic_rollback_on_failure(tmp_path: Path):
    """
    Verifies that a failure during migration execution inside BEGIN IMMEDIATE
    guarantees complete atomic rollback leaving zero partial tables.
    """
    db_file = tmp_path / "rollback_test.sqlite"
    test_db = Database(db_path=db_file)
    conn = test_db.get_connection()

    conn.execute("CREATE TABLE schema_migrations (version INT, name TEXT, applied_at TEXT, checksum TEXT);")
    conn.commit()

    failing_stmts = [
        "CREATE TABLE material_ocr_runs (id TEXT PRIMARY KEY);",
        "THIS IS INVALID SQL ERROR;",
        "CREATE TABLE material_ocr_pages (id TEXT PRIMARY KEY);"
    ]

    conn.execute("BEGIN IMMEDIATE;")
    try:
        for stmt in failing_stmts:
            conn.execute(stmt)
        conn.commit()
    except Exception:
        conn.rollback()

    tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table';").fetchall()]
    assert "material_ocr_runs" not in tables
    assert "material_ocr_pages" not in tables
    test_db.close()

# ============================================================================
# 2. Database-Level Coordinate, Dimension & Immutability Constraints
# ============================================================================

def test_database_level_coordinate_and_dimension_constraints(temp_db: Database, tmp_path: Path):
    """
    Direct SQL testing of database CHECK constraints on material_ocr_lines and material_ocr_pages:
    - Bounding box coordinates must be non-negative and in [0, 1].
    - box_x + box_width <= 1.0001
    - box_y + box_height <= 1.0001
    - Confidence must be in [0.0, 1.0].
    - Page dimensions must be positive (> 0.0).
    """
    pdf_path, sha256 = create_synthetic_pdf(tmp_path / "sql_constraint_test.pdf", pages=1)
    doc_id = seed_test_document(temp_db, "ips", "sql_constraint_test.pdf", sha256, pdf_path, page_count=1)

    conn = temp_db.get_connection()
    now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    # Insert valid run
    conn.execute(
        """
        INSERT INTO material_ocr_runs (
            id, document_id, source_document_sha256, engine, engine_version,
            os_version, dpi, recognition_level, languages, uses_language_correction,
            status, total_pages, pages_with_text, total_lines, duration_ms,
            peak_rss_bytes, created_at, started_at, completed_at
        ) VALUES ('run_check_1', ?, ?, 'AppleVision', '1.0', 'Darwin', 200, 'accurate', 'en', 1, 'in_progress', 1, 1, 1, 10.0, 1024, ?, ?, ?);
        """,
        (doc_id, sha256, now_iso, now_iso, now_iso)
    )

    # 1. Invalid Page width <= 0 rejected
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """
            INSERT INTO material_ocr_pages (id, ocr_run_id, page_number, width, height, status)
            VALUES ('pg_bad_dim', 'run_check_1', 1, 0.0, 400.0, 'completed');
            """
        )

    # Insert valid page
    conn.execute(
        """
        INSERT INTO material_ocr_pages (id, ocr_run_id, page_number, width, height, status)
        VALUES ('pg_valid_1', 'run_check_1', 1, 400.0, 400.0, 'completed');
        """
    )

    # 2. Invalid coordinate: box_x < 0 rejected
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """
            INSERT INTO material_ocr_lines (id, ocr_page_id, line_number, text, confidence, box_x, box_y, box_width, box_height)
            VALUES ('ln_neg_x', 'pg_valid_1', 1, 'text', 0.9, -0.05, 0.1, 0.2, 0.1);
            """
        )

    # 3. Invalid coordinate: box_x + box_width > 1.0001 rejected
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """
            INSERT INTO material_ocr_lines (id, ocr_page_id, line_number, text, confidence, box_x, box_y, box_width, box_height)
            VALUES ('ln_overflow_x', 'pg_valid_1', 1, 'text', 0.9, 0.9, 0.1, 0.2, 0.1);
            """
        )

    # 4. Invalid coordinate: box_y + box_height > 1.0001 rejected
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """
            INSERT INTO material_ocr_lines (id, ocr_page_id, line_number, text, confidence, box_x, box_y, box_width, box_height)
            VALUES ('ln_overflow_y', 'pg_valid_1', 1, 'text', 0.9, 0.1, 0.9, 0.2, 0.2);
            """
        )

    # 5. Invalid confidence: > 1.0 rejected
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """
            INSERT INTO material_ocr_lines (id, ocr_page_id, line_number, text, confidence, box_x, box_y, box_width, box_height)
            VALUES ('ln_bad_conf', 'pg_valid_1', 1, 'text', 1.05, 0.1, 0.1, 0.2, 0.1);
            """
        )

def test_ocr_history_immutability_triggers(temp_db: Database, tmp_path: Path):
    """
    Verifies that SQLite append-only triggers prevent any unintended UPDATE or DELETE
    operations on material_ocr_runs, material_ocr_pages, and material_ocr_lines.
    """
    pdf_path, sha256 = create_synthetic_pdf(tmp_path / "immut_test.pdf", pages=1)
    doc_id = seed_test_document(temp_db, "ips", "immut_test.pdf", sha256, pdf_path, page_count=1)

    ocr_service = VisionOCRService(materials_dir=tmp_path)
    result = ocr_service.recognize_document(pdf_path)

    persistence = OCRPersistenceService(database=temp_db)
    run_id = persistence.persist_ocr_result(doc_id, sha256, result)

    conn = temp_db.get_connection()

    # 1. Attempt UPDATE on material_ocr_runs -> Must be aborted by trigger
    with pytest.raises(sqlite3.IntegrityError) as excinfo:
        conn.execute("UPDATE material_ocr_runs SET status = 'failed' WHERE id = ?;", (run_id,))
    assert "strictly append-only: UPDATE operations are forbidden" in str(excinfo.value)

    # 2. Attempt DELETE on material_ocr_runs -> Must be aborted by trigger
    with pytest.raises(sqlite3.IntegrityError) as excinfo:
        conn.execute("DELETE FROM material_ocr_runs WHERE id = ?;", (run_id,))
    assert "strictly append-only: DELETE operations are forbidden" in str(excinfo.value)

    # 3. Attempt UPDATE on material_ocr_pages -> Must be aborted by trigger
    page_id = f"ocr_pg_{run_id}_1"
    with pytest.raises(sqlite3.IntegrityError) as excinfo:
        conn.execute("UPDATE material_ocr_pages SET raw_text = 'tampered' WHERE id = ?;", (page_id,))
    assert "strictly append-only: UPDATE operations are forbidden" in str(excinfo.value)

    # 4. Attempt DELETE on material_ocr_pages -> Must be aborted by trigger
    with pytest.raises(sqlite3.IntegrityError) as excinfo:
        conn.execute("DELETE FROM material_ocr_pages WHERE id = ?;", (page_id,))
    assert "strictly append-only: DELETE operations are forbidden" in str(excinfo.value)

# ============================================================================
# 3. Actual Backup & Restoration Verification on Disposable DB
# ============================================================================

def test_actual_backup_restoration_mechanism(tmp_path: Path):
    """
    Demonstrates actual pre-migration backup creation, migration application,
    disposable mutation, and safe restoration through BackupService:
    1. Creates a valid database at Migration 004 with baseline academic records.
    2. Takes a verified pre-migration backup.
    3. Applies Migration 005 and persists an OCR test run.
    4. Restores database from the pre-migration backup via BackupService.restore_backup().
    5. Confirms schema is reverted to Migration 004 (OCR tables are gone).
    6. Confirms original academic records are 100% restored.
    7. Validates integrity_check and foreign_key_check.
    """
    db_file = tmp_path / "restore_demo.sqlite"
    backup_dir = tmp_path / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)

    disposable_db = Database(db_path=db_file)
    conn = disposable_db.get_connection()

    # Apply migrations 001 through 004 manually to create baseline at Migration 004
    mig_dir = Path("backend/app/database/migrations/sql")
    conn.execute("CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, name TEXT, applied_at TEXT, checksum TEXT);")
    for v in [1, 2, 3, 4]:
        file_matches = list(mig_dir.glob(f"00{v}_*.sql"))
        assert len(file_matches) == 1
        stmts = split_sql_script(file_matches[0].read_text(encoding="utf-8"))
        for s in stmts:
            conn.execute(s)
        conn.execute(f"INSERT INTO schema_migrations VALUES ({v}, '{file_matches[0].stem}', '2026-11-04T00:00:00Z', 'hash');")
    conn.commit()

    baseline_topics = conn.execute("SELECT COUNT(*) FROM topics;").fetchone()[0]
    assert baseline_topics == 5  # Seed initial data has 5 topics
    assert conn.execute("SELECT MAX(version) FROM schema_migrations;").fetchone()[0] == 4

    # 2. Create pre-migration backup via BackupService
    backup_svc = BackupService(disposable_db, backup_dir=backup_dir)
    backup_meta = backup_svc.create_backup(backup_type="manual")
    backup_id = backup_meta["id"]

    # 3. Apply Migration 005
    m005_file = mig_dir / "005_create_material_ocr_tables.sql"
    m005_stmts = split_sql_script(m005_file.read_text(encoding="utf-8"))
    for s in m005_stmts:
        conn.execute(s)
    conn.execute("INSERT INTO schema_migrations VALUES (5, 'create_material_ocr_tables', '2026-11-04T00:00:00Z', 'hash5');")
    conn.commit()

    # Seed a document so document_id foreign key is satisfied
    conn.execute(
        """
        INSERT INTO documents (id, subject_id, filename, file_path, mime_type, file_size_bytes, page_count, created_at)
        VALUES ('doc_mut', 'ips', 'mut.pdf', '/tmp/mut.pdf', 'application/pdf', 100, 1, '2026-11-04T00:00:00Z');
        """
    )
    conn.commit()

    # Introduce disposable mutation: insert row into material_ocr_runs
    conn.execute(
        """
        INSERT INTO material_ocr_runs (
            id, document_id, source_document_sha256, engine, engine_version,
            os_version, dpi, recognition_level, languages, uses_language_correction,
            status, total_pages, pages_with_text, total_lines, duration_ms,
            peak_rss_bytes, created_at, started_at, completed_at
        ) VALUES ('run_mutation', 'doc_mut', 'sha', 'Engine', '1.0', 'OS', 200, 'accurate', 'en', 1, 'completed', 1, 1, 1, 1.0, 100, 't', 't', 't');
        """
    )
    conn.commit()
    assert conn.execute("SELECT COUNT(*) FROM material_ocr_runs;").fetchone()[0] == 1
    assert conn.execute("SELECT MAX(version) FROM schema_migrations;").fetchone()[0] == 5

    # 4. Restore from pre-migration backup using BackupService
    restore_result = backup_svc.restore_backup(backup_id)
    assert restore_result["status"] == "success"

    # 5. Verify restored database
    restored_conn = disposable_db.get_connection()
    restored_version = restored_conn.execute("SELECT MAX(version) FROM schema_migrations;").fetchone()[0]
    assert restored_version == 4, f"Database must be restored to Migration 004, found {restored_version}"

    # Confirm OCR tables do not exist in restored DB
    ocr_tables = [
        r[0] for r in restored_conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'material_ocr_%';"
        ).fetchall()
    ]
    assert ocr_tables == []

    # Confirm baseline academic records restored
    assert restored_conn.execute("SELECT COUNT(*) FROM topics;").fetchone()[0] == baseline_topics
    assert restored_conn.execute("PRAGMA integrity_check;").fetchone()[0] == "ok"
    assert restored_conn.execute("PRAGMA foreign_key_check;").fetchall() == []

    disposable_db.close()

# ============================================================================
# 4. API Behaviour Against Migration 004 (Unapplied Migration Handling)
# ============================================================================

def test_api_behaviour_against_migration_004(client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """
    Verifies that calling OCR retrieval endpoints against a database at Migration 004:
    - Never raises an uncontrolled SQLite exception or HTTP 500.
    - Returns a controlled HTTP 503 Service Unavailable indicating OCR storage is not available.
    - Preserves existing document and other application APIs without regression.
    """
    db_file = tmp_path / "m004_api_test.sqlite"
    m004_db = Database(db_path=db_file)
    conn = m004_db.get_connection()

    # Apply only migrations 1, 2, 3, 4
    mig_dir = Path("backend/app/database/migrations/sql")
    conn.execute("CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, name TEXT, applied_at TEXT, checksum TEXT);")
    for v in [1, 2, 3, 4]:
        file_matches = list(mig_dir.glob(f"00{v}_*.sql"))
        stmts = split_sql_script(file_matches[0].read_text(encoding="utf-8"))
        for s in stmts:
            conn.execute(s)
        conn.execute(f"INSERT INTO schema_migrations VALUES ({v}, '{file_matches[0].stem}', '2026-11-04T00:00:00Z', 'hash');")
    conn.commit()

    # Point materials router and connection to this Migration 004 database
    import app.routers.materials as r_materials
    monkeypatch.setattr(r_materials, "db", m004_db)

    # 1. OCR run detail on Migration 004 -> HTTP 503
    res_run = client.get("/api/v1/materials/ocr-runs/any_run_id")
    assert res_run.status_code == 503
    assert "OCR storage is not available" in res_run.json()["detail"]

    # 2. OCR page detail on Migration 004 -> HTTP 503
    res_page = client.get("/api/v1/materials/ocr-runs/any_run_id/pages/1")
    assert res_page.status_code == 503
    assert "OCR storage is not available" in res_page.json()["detail"]

    # 3. Document OCR runs on Migration 004 -> HTTP 503 (or 404 if doc not found)
    # Seed a document first to verify document lookup succeeds but OCR storage returns 503
    pdf_path, sha = create_synthetic_pdf(tmp_path / "seed_doc.pdf")
    doc_id = seed_test_document(m004_db, "ips", "seed_doc.pdf", sha, pdf_path)

    res_doc_runs = client.get(f"/api/v1/materials/{doc_id}/ocr-runs")
    assert res_doc_runs.status_code == 503
    assert "OCR storage is not available" in res_doc_runs.json()["detail"]

    # 4. Standard document detail endpoint -> Returns HTTP 200 normally (unaffected!)
    res_doc = client.get(f"/api/v1/materials/{doc_id}")
    assert res_doc.status_code == 200
    assert res_doc.json()["id"] == doc_id

    m004_db.close()

# ============================================================================
# 5. Data Consistency Validation
# ============================================================================

def test_data_consistency_page_line_count_mismatch(temp_db: Database, tmp_path: Path):
    """Verifies that a mismatch between page line_count and len(lines) is rejected with OCRDataConsistencyError."""
    pdf_path, sha256 = create_synthetic_pdf(tmp_path / "consist_line_count.pdf", pages=1)
    doc_id = seed_test_document(temp_db, "ips", "consist_line_count.pdf", sha256, pdf_path, page_count=1)

    bad_result = OCRDocumentResultSchema(
        engine="AppleVision", engine_version="1.0.0", os_version="Darwin", dpi=200,
        uses_language_correction=True, recognition_level="accurate",
        total_pages=1, pages_with_text=1, total_lines=1, total_duration_ms=50.0, peak_rss_bytes=1024,
        pages=[
            OCRPageResultSchema(
                page_number=1, width=400.0, height=400.0, status="completed",
                raw_text="Line 1",
                line_count=2,  # CLAIMS 2 LINES, BUT ONLY PROVIDES 1
                lines=[
                    OCRLineSchema(line_number=1, text="Line 1", confidence=0.9, bounding_box=[0.1, 0.1, 0.5, 0.1])
                ],
                render_time_ms=5.0, recognize_time_ms=10.0, total_page_time_ms=15.0, mean_confidence=0.9
            )
        ]
    )

    persistence = OCRPersistenceService(database=temp_db)
    with pytest.raises(OCRDataConsistencyError) as excinfo:
        persistence.persist_ocr_result(doc_id, sha256, bad_result)
    assert "does not match actual line records count" in str(excinfo.value)

def test_data_consistency_incomplete_or_disordered_pages(temp_db: Database, tmp_path: Path):
    """Verifies that non-sequential or missing page numbers are rejected with OCRDataConsistencyError."""
    pdf_path, sha256 = create_synthetic_pdf(tmp_path / "consist_pages.pdf", pages=2)
    doc_id = seed_test_document(temp_db, "ips", "consist_pages.pdf", sha256, pdf_path, page_count=2)

    bad_result = OCRDocumentResultSchema(
        engine="AppleVision", engine_version="1.0.0", os_version="Darwin", dpi=200,
        uses_language_correction=True, recognition_level="accurate",
        total_pages=2, pages_with_text=0, total_lines=0, total_duration_ms=50.0, peak_rss_bytes=1024,
        pages=[
            OCRPageResultSchema(
                page_number=1, width=400.0, height=400.0, status="no_text", raw_text="", line_count=0, lines=[],
                render_time_ms=5.0, recognize_time_ms=5.0, total_page_time_ms=10.0, mean_confidence=0.0
            ),
            OCRPageResultSchema(
                page_number=3,  # GAPPED PAGE NUMBER (expected page 2, got 3)
                width=400.0, height=400.0, status="no_text", raw_text="", line_count=0, lines=[],
                render_time_ms=5.0, recognize_time_ms=5.0, total_page_time_ms=10.0, mean_confidence=0.0
            )
        ]
    )

    persistence = OCRPersistenceService(database=temp_db)
    with pytest.raises(OCRDataConsistencyError) as excinfo:
        persistence.persist_ocr_result(doc_id, sha256, bad_result)
    assert "Incomplete or disordered page numbers" in str(excinfo.value)

def test_data_consistency_raw_text_vs_line_text_contract(temp_db: Database, tmp_path: Path):
    """Verifies that raw_text failing to match newline-joined lines is rejected with OCRDataConsistencyError."""
    pdf_path, sha256 = create_synthetic_pdf(tmp_path / "consist_text.pdf", pages=1)
    doc_id = seed_test_document(temp_db, "ips", "consist_text.pdf", sha256, pdf_path, page_count=1)

    bad_result = OCRDocumentResultSchema(
        engine="AppleVision", engine_version="1.0.0", os_version="Darwin", dpi=200,
        uses_language_correction=True, recognition_level="accurate",
        total_pages=1, pages_with_text=1, total_lines=2, total_duration_ms=50.0, peak_rss_bytes=1024,
        pages=[
            OCRPageResultSchema(
                page_number=1, width=400.0, height=400.0, status="completed",
                raw_text="Line 1 TAMPERED Line 2",  # DOES NOT MATCH "\n".join(lines)
                line_count=2,
                lines=[
                    OCRLineSchema(line_number=1, text="Line 1", confidence=0.9, bounding_box=[0.1, 0.1, 0.5, 0.1]),
                    OCRLineSchema(line_number=2, text="Line 2", confidence=0.9, bounding_box=[0.1, 0.2, 0.5, 0.1])
                ],
                render_time_ms=5.0, recognize_time_ms=10.0, total_page_time_ms=15.0, mean_confidence=0.9
            )
        ]
    )

    persistence = OCRPersistenceService(database=temp_db)
    with pytest.raises(OCRDataConsistencyError) as excinfo:
        persistence.persist_ocr_result(doc_id, sha256, bad_result)
    assert "raw_text does not match newline-joined line texts" in str(excinfo.value)

def test_data_consistency_run_totals_mismatch(temp_db: Database, tmp_path: Path):
    """Verifies that run-level totals (total_lines) disagreeing with page sums are rejected."""
    pdf_path, sha256 = create_synthetic_pdf(tmp_path / "consist_totals.pdf", pages=1)
    doc_id = seed_test_document(temp_db, "ips", "consist_totals.pdf", sha256, pdf_path, page_count=1)

    bad_result = OCRDocumentResultSchema(
        engine="AppleVision", engine_version="1.0.0", os_version="Darwin", dpi=200,
        uses_language_correction=True, recognition_level="accurate",
        total_pages=1, pages_with_text=1,
        total_lines=999,  # RUN CLAIMS 999 LINES, BUT PAGE ONLY HAS 1
        total_duration_ms=50.0, peak_rss_bytes=1024,
        pages=[
            OCRPageResultSchema(
                page_number=1, width=400.0, height=400.0, status="completed",
                raw_text="Single Line", line_count=1,
                lines=[
                    OCRLineSchema(line_number=1, text="Single Line", confidence=0.9, bounding_box=[0.1, 0.1, 0.5, 0.1])
                ],
                render_time_ms=5.0, recognize_time_ms=10.0, total_page_time_ms=15.0, mean_confidence=0.9
            )
        ]
    )

    persistence = OCRPersistenceService(database=temp_db)
    with pytest.raises(OCRDataConsistencyError) as excinfo:
        persistence.persist_ocr_result(doc_id, sha256, bad_result)
    assert "Run total_lines (999) does not match sum of page lines (1)" in str(excinfo.value)

# ============================================================================
# 6. Complete OCR Run Persistence (Real TC_2.pdf & Synthetic)
# ============================================================================

def test_persist_complete_tc_2_ocr_run(temp_db: Database):
    """
    Verifies full end-to-end recognition and persistence of all 22 pages of TC_2.pdf:
    - Retains exact page count (22) and line count (672).
    - Retains blank placeholder pages (17-22) with status 'no_text'.
    - Preserves exact raw recognized text and lower-left bounding boxes.
    - Never modifies original text or coordinates.
    """
    tc2_path = settings.resolved_materials_dir / "666e58ad4a238c169de31607f8aff7ba2540451e0216b21f8aa86460e8ef4e27_TC_2.pdf"
    if not tc2_path.exists():
        pytest.skip("TC_2.pdf not present in materials directory")

    sha256 = "666e58ad4a238c169de31607f8aff7ba2540451e0216b21f8aa86460e8ef4e27"
    doc_id = seed_test_document(temp_db, "ips", "TC_2.pdf", sha256, tc2_path, page_count=22)

    # Recognize via VisionOCRService
    ocr_service = VisionOCRService(materials_dir=settings.resolved_materials_dir)
    doc_result = ocr_service.recognize_document(tc2_path, dpi=200)

    # Persist via OCRPersistenceService
    persistence = OCRPersistenceService(database=temp_db)
    run_id = persistence.persist_ocr_result(
        document_id=doc_id,
        source_document_sha256=sha256,
        ocr_result=doc_result
    )

    assert run_id.startswith("ocr_run_")

    # Verify run record
    run_dict = persistence.get_run_detail(run_id, include_pages=True)
    assert run_dict is not None
    assert run_dict["document_id"] == doc_id
    assert run_dict["source_document_sha256"] == sha256
    assert run_dict["total_pages"] == 22
    assert run_dict["pages_with_text"] == 16
    assert run_dict["total_lines"] == 672
    assert run_dict["status"] == "completed"
    assert len(run_dict["pages"]) == 22

    # Verify sequential page ordering
    page_numbers = [p["page_number"] for p in run_dict["pages"]]
    assert page_numbers == list(range(1, 23))

    # Verify Page 1 (Printed text)
    p1 = persistence.get_page_detail(run_id, 1, include_lines=True)
    assert p1["status"] == "completed"
    assert p1["line_count"] == 64
    assert "Hello Learners!" in p1["raw_text"]
    assert len(p1["lines"]) == 64
    first_line = p1["lines"][0]
    assert 0.0 <= first_line["confidence"] <= 1.0
    assert 0.0 <= first_line["box_x"] <= 1.0
    assert 0.0 <= first_line["box_y"] <= 1.0

    # Verify Page 11 (Handwritten pseudocode)
    p11 = persistence.get_page_detail(run_id, 11, include_lines=True)
    assert p11["status"] == "completed"
    assert p11["line_count"] == 19
    assert "int candidate" in p11["raw_text"]

    # Verify Pages 17-22 (Verified blank pages retained)
    for p_num in range(17, 23):
        p_blank = persistence.get_page_detail(run_id, p_num, include_lines=True)
        assert p_blank["status"] == "no_text"
        assert p_blank["line_count"] == 0
        assert p_blank["raw_text"] == ""
        assert p_blank["lines"] == []

# ============================================================================
# 7. Multiple Runs Append-Only History (No Overwriting)
# ============================================================================

def test_multiple_ocr_runs_same_document_independent(temp_db: Database, tmp_path: Path):
    """
    Verifies that running OCR multiple times on the same document creates distinct
    runs and never overwrites previous history.
    """
    pdf_path, sha256 = create_synthetic_pdf(tmp_path / "multi_run.pdf", pages=2)
    doc_id = seed_test_document(temp_db, "ips", "multi_run.pdf", sha256, pdf_path, page_count=2)

    ocr_service = VisionOCRService(materials_dir=tmp_path)
    result = ocr_service.recognize_document(pdf_path)

    persistence = OCRPersistenceService(database=temp_db)

    # First run
    run_1 = persistence.persist_ocr_result(doc_id, sha256, result)
    # Second run
    run_2 = persistence.persist_ocr_result(doc_id, sha256, result)

    assert run_1 != run_2

    runs = persistence.get_runs_for_document(doc_id)
    assert len(runs) == 2
    run_ids = {r["id"] for r in runs}
    assert run_1 in run_ids and run_2 in run_ids

# ============================================================================
# 8. Service-Level Validation & Edge Cases
# ============================================================================

def test_invalid_confidence_rejected_with_atomic_rollback(temp_db: Database, tmp_path: Path):
    """Verifies that invalid confidence (>1.0 or <0.0) is rejected and leaves zero partial rows."""
    pdf_path, sha256 = create_synthetic_pdf(tmp_path / "conf_test.pdf", pages=1)
    doc_id = seed_test_document(temp_db, "ips", "conf_test.pdf", sha256, pdf_path, page_count=1)

    bad_result = OCRDocumentResultSchema(
        engine="AppleVision",
        engine_version="1.0.0",
        os_version="Darwin",
        dpi=200,
        uses_language_correction=True,
        recognition_level="accurate",
        total_pages=1,
        pages_with_text=1,
        total_lines=1,
        total_duration_ms=100.0,
        peak_rss_bytes=1024,
        pages=[
            OCRPageResultSchema(
                page_number=1,
                width=400.0,
                height=400.0,
                status="completed",
                raw_text="Test Line",
                line_count=1,
                lines=[
                    OCRLineSchema(
                        line_number=1,
                        text="Test Line",
                        confidence=0.8,
                        bounding_box=[0.1, 0.1, 0.5, 0.1]
                    )
                ],
                render_time_ms=10.0,
                recognize_time_ms=20.0,
                total_page_time_ms=30.0,
                mean_confidence=0.8
            )
        ]
    )

    persistence = OCRPersistenceService(database=temp_db)
    # Force confidence to 1.5 to test service-level validation
    bad_result.pages[0].lines[0].confidence = 1.5

    with pytest.raises(OCRInvalidConfidenceError) as excinfo:
        persistence.persist_ocr_result(doc_id, sha256, bad_result)
    assert "invalid confidence" in str(excinfo.value)

    # Verify zero rows persisted
    conn = temp_db.get_connection()
    assert conn.execute("SELECT COUNT(*) FROM material_ocr_runs;").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM material_ocr_pages;").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM material_ocr_lines;").fetchone()[0] == 0

def test_invalid_coordinates_rejected_with_atomic_rollback(temp_db: Database, tmp_path: Path):
    """Verifies that bounding boxes extending outside the page are rejected with rollback."""
    pdf_path, sha256 = create_synthetic_pdf(tmp_path / "coord_test.pdf", pages=1)
    doc_id = seed_test_document(temp_db, "ips", "coord_test.pdf", sha256, pdf_path, page_count=1)

    bad_result = OCRDocumentResultSchema(
        engine="AppleVision",
        engine_version="1.0.0",
        os_version="Darwin",
        dpi=200,
        uses_language_correction=True,
        recognition_level="accurate",
        total_pages=1,
        pages_with_text=1,
        total_lines=1,
        total_duration_ms=100.0,
        peak_rss_bytes=1024,
        pages=[
            OCRPageResultSchema(
                page_number=1,
                width=400.0,
                height=400.0,
                status="completed",
                raw_text="Over Boundary",
                line_count=1,
                lines=[
                    OCRLineSchema(
                        line_number=1,
                        text="Over Boundary",
                        confidence=0.9,
                        bounding_box=[0.9, 0.1, 0.3, 0.1]  # 0.9 + 0.3 = 1.2 > 1.0 (extends outside page)
                    )
                ],
                render_time_ms=10.0,
                recognize_time_ms=20.0,
                total_page_time_ms=30.0,
                mean_confidence=0.9
            )
        ]
    )

    persistence = OCRPersistenceService(database=temp_db)
    with pytest.raises(OCRInvalidCoordinatesError) as excinfo:
        persistence.persist_ocr_result(doc_id, sha256, bad_result)
    assert "extends beyond page" in str(excinfo.value)

    # Verify atomic rollback
    conn = temp_db.get_connection()
    assert conn.execute("SELECT COUNT(*) FROM material_ocr_runs;").fetchone()[0] == 0

def test_source_hash_mismatch_rejected(temp_db: Database, tmp_path: Path):
    """Verifies that an OCR run reporting an incorrect document hash is rejected."""
    pdf_path, sha256 = create_synthetic_pdf(tmp_path / "hash_test.pdf", pages=1)
    doc_id = seed_test_document(temp_db, "ips", "hash_test.pdf", sha256, pdf_path, page_count=1)

    ocr_service = VisionOCRService(materials_dir=tmp_path)
    result = ocr_service.recognize_document(pdf_path)

    persistence = OCRPersistenceService(database=temp_db)
    with pytest.raises(OCRDocumentHashMismatchError) as excinfo:
        persistence.persist_ocr_result(
            document_id=doc_id,
            source_document_sha256="wrong_hash_0000000000000000000000000000000000000000000000000000000000",
            ocr_result=result
        )
    assert "SHA-256 mismatch" in str(excinfo.value)

def test_nonexistent_document_rejected(temp_db: Database, tmp_path: Path):
    """Verifies that referencing a non-existent document ID is rejected."""
    pdf_path, sha256 = create_synthetic_pdf(tmp_path / "missing_doc.pdf", pages=1)
    ocr_service = VisionOCRService(materials_dir=tmp_path)
    result = ocr_service.recognize_document(pdf_path)

    persistence = OCRPersistenceService(database=temp_db)
    with pytest.raises(OCRDocumentNotFoundError) as excinfo:
        persistence.persist_ocr_result("doc_non_existent_123", sha256, result)
    assert "does not exist" in str(excinfo.value)

def test_duplicate_page_numbers_rejected(temp_db: Database, tmp_path: Path):
    """Verifies that duplicate page numbers within a run are rejected."""
    pdf_path, sha256 = create_synthetic_pdf(tmp_path / "dup_page.pdf", pages=1)
    doc_id = seed_test_document(temp_db, "ips", "dup_page.pdf", sha256, pdf_path, page_count=1)

    dup_result = OCRDocumentResultSchema(
        engine="AppleVision",
        engine_version="1.0.0",
        os_version="Darwin",
        dpi=200,
        uses_language_correction=True,
        recognition_level="accurate",
        total_pages=2,
        pages_with_text=0,
        total_lines=0,
        total_duration_ms=50.0,
        peak_rss_bytes=1024,
        pages=[
            OCRPageResultSchema(
                page_number=1, width=100.0, height=100.0, status="no_text",
                raw_text="", line_count=0, lines=[], render_time_ms=5.0,
                recognize_time_ms=5.0, total_page_time_ms=10.0, mean_confidence=0.0
            ),
            OCRPageResultSchema(
                page_number=1,  # DUPLICATE PAGE 1
                width=100.0, height=100.0, status="no_text",
                raw_text="", line_count=0, lines=[], render_time_ms=5.0,
                recognize_time_ms=5.0, total_page_time_ms=10.0, mean_confidence=0.0
            )
        ]
    )

    persistence = OCRPersistenceService(database=temp_db)
    with pytest.raises(OCRDuplicatePageError) as excinfo:
        persistence.persist_ocr_result(doc_id, sha256, dup_result)
    assert "Duplicate page numbers detected" in str(excinfo.value)

# ============================================================================
# 9. Document Deletion Retention (ON DELETE RESTRICT)
# ============================================================================

def test_document_deletion_restricted_when_ocr_run_exists(temp_db: Database, tmp_path: Path):
    """
    Verifies that attempting to delete a document that has recorded OCR runs is
    strictly prevented by database foreign key constraint (ON DELETE RESTRICT).
    """
    pdf_path, sha256 = create_synthetic_pdf(tmp_path / "restrict_test.pdf", pages=1)
    doc_id = seed_test_document(temp_db, "ips", "restrict_test.pdf", sha256, pdf_path, page_count=1)

    ocr_service = VisionOCRService(materials_dir=tmp_path)
    result = ocr_service.recognize_document(pdf_path)

    persistence = OCRPersistenceService(database=temp_db)
    persistence.persist_ocr_result(doc_id, sha256, result)

    conn = temp_db.get_connection()
    with pytest.raises(sqlite3.IntegrityError) as excinfo:
        conn.execute("DELETE FROM documents WHERE id = ?;", (doc_id,))
    assert "FOREIGN KEY constraint failed" in str(excinfo.value)

# ============================================================================
# 10. Authenticated Retrieval API Endpoints
# ============================================================================

def test_authenticated_ocr_retrieval_endpoints(client: TestClient, temp_db: Database, tmp_path: Path):
    """
    Verifies the three authenticated retrieval endpoints:
    1. GET /api/v1/materials/{document_id}/ocr-runs
    2. GET /api/v1/materials/ocr-runs/{run_id}
    3. GET /api/v1/materials/ocr-runs/{run_id}/pages/{page_number}
    Confirms zero internal filesystem paths are exposed.
    """
    pdf_path, sha256 = create_synthetic_pdf(tmp_path / "api_test.pdf", pages=2)
    doc_id = seed_test_document(temp_db, "ips", "api_test.pdf", sha256, pdf_path, page_count=2)

    ocr_service = VisionOCRService(materials_dir=tmp_path)
    result = ocr_service.recognize_document(pdf_path)

    persistence = OCRPersistenceService(database=temp_db)
    run_id = persistence.persist_ocr_result(doc_id, sha256, result)

    # 1. List runs for document
    res1 = client.get(f"/api/v1/materials/{doc_id}/ocr-runs")
    assert res1.status_code == 200
    runs = res1.json()
    assert len(runs) == 1
    assert runs[0]["id"] == run_id
    assert runs[0]["document_id"] == doc_id
    # Confirm no file_path leaked
    assert "file_path" not in runs[0]

    # 2. Get run detail
    res2 = client.get(f"/api/v1/materials/ocr-runs/{run_id}")
    assert res2.status_code == 200
    run_detail = res2.json()
    assert run_detail["id"] == run_id
    assert len(run_detail["pages"]) == 2
    assert "file_path" not in run_detail

    # 3. Get page detail
    res3 = client.get(f"/api/v1/materials/ocr-runs/{run_id}/pages/1")
    assert res3.status_code == 200
    page_detail = res3.json()
    assert page_detail["page_number"] == 1
    assert page_detail["ocr_run_id"] == run_id
    assert "file_path" not in page_detail

    # 4. Non-existent run / page
    assert client.get("/api/v1/materials/ocr-runs/non_existent").status_code == 404
    assert client.get(f"/api/v1/materials/ocr-runs/{run_id}/pages/999").status_code == 404
    assert client.get(f"/api/v1/materials/ocr-runs/{run_id}/pages/0").status_code == 400

# ============================================================================
# 11. Isolated Disposable Database Migration 007 Baseline Verification
# ============================================================================

def test_fresh_disposable_database_migrates_to_version_007(tmp_path: Path):
    """
    Verifies that a fresh, uninitialized SQLite database starts without migration
    records and successfully migrates through the authorized baseline (version 7).
    Validates:
    - Initial state: no schema_migrations table.
    - Application of migrations 001 through 007 in sequence.
    - All expected tables from migrations 001-007 are created.
    - Added columns in study_sessions, daily_targets, daily_target_tasks, revision_queue.
    - All append-only and immutability triggers (003, 005, 006) exist.
    - Performance indexes exist.
    - PRAGMA integrity_check == 'ok' and PRAGMA foreign_key_check is empty.
    """
    db_file = tmp_path / "fresh_test.sqlite"
    test_db = Database(db_path=db_file)
    conn = test_db.get_connection()

    # Initial check: no tables exist
    initial_tables = [
        r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table';").fetchall()
    ]
    assert "schema_migrations" not in initial_tables

    # Run migrations up to authorized limit (7)
    runner = MigrationRunner(test_db)
    applied = runner.run_migrations(target_version=settings.max_authorized_migration)
    assert applied == [1, 2, 3, 4, 5, 6, 7]
    assert runner.get_current_version() == 7

    # Verify tables from all phases exist
    tables = [
        r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%';"
        ).fetchall()
    ]
    expected_tables = {
        "schema_migrations", "subjects", "topics", "subtopics", "terms",
        "topic_prerequisites", "questions", "question_banks", "test_cases",
        "attempts", "documents", "document_chunks", "document_topic_links",
        "document_subtopic_links", "quotes", "quote_history", "app_settings",
        "api_usage_ledger", "backup_records", "material_ocr_runs",
        "material_ocr_pages", "material_ocr_lines", "material_ocr_regions",
        "material_ocr_region_lines", "material_ocr_corrections",
        "study_sessions", "daily_targets", "daily_target_tasks",
        "revision_queue", "study_recommendations"
    }
    for expected in expected_tables:
        assert expected in tables, f"Expected table '{expected}' missing from migrated database"

    # Verify added columns from Migration 007
    ss_cols = [c[1] for c in conn.execute("PRAGMA table_info(study_sessions);").fetchall()]
    for col in ["topic_id", "subtopic_id", "active_duration_seconds", "paused_duration_seconds", "questions_failed", "coding_submissions_count", "status", "reflection"]:
        assert col in ss_cols, f"Column '{col}' missing from study_sessions"

    dt_cols = [c[1] for c in conn.execute("PRAGMA table_info(daily_targets);").fetchall()]
    for col in ["target_duration_minutes", "focus_subjects", "notes"]:
        assert col in dt_cols, f"Column '{col}' missing from daily_targets"

    dtt_cols = [c[1] for c in conn.execute("PRAGMA table_info(daily_target_tasks);").fetchall()]
    for col in ["subject_id", "topic_id", "activity_type", "target_count", "completed_count"]:
        assert col in dtt_cols, f"Column '{col}' missing from daily_target_tasks"

    rq_cols = [c[1] for c in conn.execute("PRAGMA table_info(revision_queue);").fetchall()]
    for col in ["interval_days", "review_count", "postponed_until", "status", "explanation"]:
        assert col in rq_cols, f"Column '{col}' missing from revision_queue"

    # Verify triggers exist (003, 005, 006)
    triggers = [
        r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='trigger';").fetchall()
    ]
    assert "trg_prevent_attempts_update" in triggers
    assert "trg_prevent_attempts_delete" in triggers
    assert "trg_prevent_ocr_runs_update" in triggers
    assert "trg_prevent_ocr_pages_delete" in triggers
    assert "trg_prevent_ocr_lines_update" in triggers
    assert "trg_prevent_ocr_regions_raw_update" in triggers
    assert "trg_prevent_ocr_corrections_update" in triggers

    # Verify integrity and foreign keys
    assert conn.execute("PRAGMA integrity_check;").fetchone()[0] == "ok"
    assert conn.execute("PRAGMA foreign_key_check;").fetchall() == []
    test_db.close()


def test_existing_version_007_database_remains_unchanged(tmp_path: Path):
    """
    Verifies that when the migration runner executes against an existing
    database already at version 7:
    - Zero additional migrations are performed.
    - Existing migration records remain unchanged.
    - Schema objects and table counts remain unchanged.
    """
    db_file = tmp_path / "v7_existing_test.sqlite"
    test_db = Database(db_path=db_file)
    runner = MigrationRunner(test_db)
    
    # Setup initial v7 database
    runner.run_migrations(target_version=7)
    assert runner.get_current_version() == 7

    conn = test_db.get_connection()
    records_before = conn.execute(
        "SELECT version, name, applied_at, checksum FROM schema_migrations ORDER BY version;"
    ).fetchall()
    schema_before = conn.execute(
        "SELECT type, name, sql FROM sqlite_master ORDER BY type, name;"
    ).fetchall()

    # Re-run migration runner against the existing v7 database
    applied_again = runner.run_migrations(target_version=settings.max_authorized_migration)
    assert applied_again == [], "Migration runner must apply zero migrations on an up-to-date v7 database"
    assert runner.get_current_version() == 7

    # Verify records and schema remain identical
    records_after = conn.execute(
        "SELECT version, name, applied_at, checksum FROM schema_migrations ORDER BY version;"
    ).fetchall()
    schema_after = conn.execute(
        "SELECT type, name, sql FROM sqlite_master ORDER BY type, name;"
    ).fetchall()

    assert records_before == records_after, "Migration history must remain unchanged"
    assert schema_before == schema_after, "Schema objects must remain completely unchanged"
    test_db.close()


def test_version_004_database_upgrades_to_version_007(tmp_path: Path):
    """
    Verifies that a database at version 4 (pre-OCR baseline) safely and
    successfully upgrades through version 7 when the migration runner executes.
    Validates:
    - Migration 004 baseline preserved.
    - Exactly migrations [5, 6, 7] applied.
    - Final version reaches 7.
    - Pre-existing records remain unmutated.
    - PRAGMA integrity_check and foreign_key_check pass.
    """
    db_file = tmp_path / "v4_upgrade_test.sqlite"
    test_db = Database(db_path=db_file)
    runner = MigrationRunner(test_db)
    
    # Build a clean v4 baseline
    applied_v4 = runner.run_migrations(target_version=4)
    assert applied_v4 == [1, 2, 3, 4]
    assert runner.get_current_version() == 4

    conn = test_db.get_connection()
    # Add a sample attempt to verify preservation
    conn.execute(
        """
        INSERT INTO attempts (
            id, question_id, subject_id, attempt_type, is_correct,
            score_percent, passed_test_cases, total_test_cases, attempted_at
        ) VALUES ('test_att_v4', 'q-ips-4', 'ips', 'coding', 1, 100.0, 3, 3, '2026-11-05T00:00:00Z');
        """
    )
    conn.commit()

    baseline_topics = conn.execute("SELECT COUNT(*) FROM topics;").fetchone()[0]
    baseline_attempts = conn.execute("SELECT COUNT(*) FROM attempts;").fetchone()[0]

    # Upgrade to version 7
    applied_upgrade = runner.run_migrations(target_version=7)
    assert applied_upgrade == [5, 6, 7], "Expected migrations 005, 006, 007 to be applied"
    assert runner.get_current_version() == 7

    # Verify OCR and planner tables now exist
    tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table';").fetchall()]
    assert "material_ocr_runs" in tables
    assert "material_ocr_regions" in tables
    assert "study_recommendations" in tables

    # Verify baseline data remains intact
    assert conn.execute("SELECT COUNT(*) FROM topics;").fetchone()[0] == baseline_topics
    assert conn.execute("SELECT COUNT(*) FROM attempts;").fetchone()[0] == baseline_attempts
    assert conn.execute("SELECT id FROM attempts WHERE id='test_att_v4';").fetchone()[0] == "test_att_v4"

    # Integrity & FK verification
    assert conn.execute("PRAGMA integrity_check;").fetchone()[0] == "ok"
    assert conn.execute("PRAGMA foreign_key_check;").fetchall() == []
    test_db.close()


def test_migration_failure_safety_and_checksum_integrity(tmp_path: Path):
    """
    Verifies that:
    1. Historical migration checksums are not silently rewritten or modified in schema_migrations.
    2. A partially failed migration rolls back atomically, leaving database version and integrity intact.
    """
    db_file = tmp_path / "failure_safety_test.sqlite"
    test_db = Database(db_path=db_file)
    runner = MigrationRunner(test_db)
    
    # Migrate to version 4
    runner.run_migrations(target_version=4)
    conn = test_db.get_connection()
    v4_checksums = dict(
        conn.execute("SELECT version, checksum FROM schema_migrations ORDER BY version;").fetchall()
    )

    # Re-run runner to 7
    runner.run_migrations(target_version=7)
    v7_checksums = dict(
        conn.execute("SELECT version, checksum FROM schema_migrations ORDER BY version;").fetchall()
    )

    # Confirm historical checksums for v1-v4 were NOT rewritten
    for v in [1, 2, 3, 4]:
        assert v7_checksums[v] == v4_checksums[v], f"Historical checksum for version {v} was unexpectedly modified"

    # Test failure safety: inject a broken pending migration (008) in a temporary migration directory
    from app.database.migrations import runner as runner_mod
    mig_dir = tmp_path / "sql_test"
    mig_dir.mkdir()
    for p in runner_mod.MIGRATIONS_DIR.glob("*.sql"):
        shutil.copy2(p, mig_dir)

    # Add invalid SQL statement in migration 008
    (mig_dir / "008_broken_migration.sql").write_text("CREATE INVALID SYNTAX HERE;")

    old_mig_dir = runner_mod.MIGRATIONS_DIR
    try:
        runner_mod.MIGRATIONS_DIR = mig_dir
        with pytest.raises(Exception):
            runner.run_migrations(target_version=8)

        # Confirm atomic rollback: version remains 7, migration 008 was NOT recorded
        assert runner.get_current_version() == 7
        conn = test_db.get_connection()
        assert conn.execute("SELECT COUNT(*) FROM schema_migrations WHERE version=8;").fetchone()[0] == 0
        assert conn.execute("PRAGMA integrity_check;").fetchone()[0] == "ok"
    finally:
        runner_mod.MIGRATIONS_DIR = old_mig_dir
        test_db.close()
