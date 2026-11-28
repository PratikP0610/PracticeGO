import logging
import sqlite3
from typing import Any
from app.database.connection import Database

logger = logging.getLogger("practicego.ocr_repo")

class OCRStorageUnavailableError(Exception):
    """Raised when material_ocr tables do not exist in the database (Migration 005 pending)."""
    pass

class OCRRepository:
    """
    Repository for storing and querying material OCR processing runs,
    per-page recognition records, and per-line bounding boxes and confidence.
    """
    def __init__(self, db: Database):
        self.db = db

    def tables_exist(self) -> bool:
        """Checks whether the material_ocr_* tables exist in the active database."""
        try:
            conn = self.db.get_connection()
            cursor = conn.execute(
                "SELECT count(*) FROM sqlite_master WHERE type='table' AND name='material_ocr_runs';"
            )
            return cursor.fetchone()[0] > 0
        except Exception:
            return False

    def ensure_tables_exist(self) -> None:
        """Raises OCRStorageUnavailableError if OCR tables have not been created."""
        if not self.tables_exist():
            raise OCRStorageUnavailableError(
                "OCR storage tables do not exist. Required database migration 005 has not been applied."
            )

    def save_run(self, conn: sqlite3.Connection, run_data: dict[str, Any]) -> None:
        """Inserts a single material_ocr_runs record."""
        query = """
        INSERT INTO material_ocr_runs (
            id, document_id, source_document_sha256, engine, engine_version,
            os_version, dpi, recognition_level, languages, uses_language_correction,
            status, total_pages, pages_with_text, total_lines, duration_ms,
            peak_rss_bytes, created_at, started_at, completed_at, error_message
        ) VALUES (
            ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
        );
        """
        conn.execute(query, (
            run_data["id"],
            run_data["document_id"],
            run_data["source_document_sha256"],
            run_data["engine"],
            run_data["engine_version"],
            run_data["os_version"],
            run_data["dpi"],
            run_data["recognition_level"],
            run_data.get("languages", "en"),
            1 if run_data.get("uses_language_correction", True) else 0,
            run_data["status"],
            run_data["total_pages"],
            run_data["pages_with_text"],
            run_data["total_lines"],
            run_data["duration_ms"],
            run_data["peak_rss_bytes"],
            run_data["created_at"],
            run_data["started_at"],
            run_data["completed_at"],
            run_data.get("error_message")
        ))

    def save_page(self, conn: sqlite3.Connection, page_data: dict[str, Any]) -> None:
        """Inserts a single material_ocr_pages record."""
        query = """
        INSERT INTO material_ocr_pages (
            id, ocr_run_id, page_number, width, height, status,
            raw_text, line_count, render_time_ms, recognize_time_ms, error_message
        ) VALUES (
            ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
        );
        """
        conn.execute(query, (
            page_data["id"],
            page_data["ocr_run_id"],
            page_data["page_number"],
            page_data["width"],
            page_data["height"],
            page_data["status"],
            page_data.get("raw_text", ""),
            page_data.get("line_count", 0),
            page_data.get("render_time_ms", 0.0),
            page_data.get("recognize_time_ms", 0.0),
            page_data.get("error_message")
        ))

    def save_line(self, conn: sqlite3.Connection, line_data: dict[str, Any]) -> None:
        """Inserts a single material_ocr_lines record."""
        query = """
        INSERT INTO material_ocr_lines (
            id, ocr_page_id, line_number, text, confidence,
            box_x, box_y, box_width, box_height
        ) VALUES (
            ?, ?, ?, ?, ?, ?, ?, ?, ?
        );
        """
        conn.execute(query, (
            line_data["id"],
            line_data["ocr_page_id"],
            line_data["line_number"],
            line_data["text"],
            line_data["confidence"],
            line_data["box_x"],
            line_data["box_y"],
            line_data["box_width"],
            line_data["box_height"]
        ))

    def save_full_run_atomic(
        self,
        conn: sqlite3.Connection,
        run_data: dict[str, Any],
        pages_data: list[dict[str, Any]],
        lines_data: list[dict[str, Any]],
        finalize: bool = True
    ) -> str:
        """
        Persists an entire OCR run with all pages and lines in a single transactional block.
        Inserts run initially in 'in_progress' state to populate pages and lines, then finalizes
        if finalize=True.
        Caller must manage transaction boundary (BEGIN / COMMIT / ROLLBACK).
        """
        self.ensure_tables_exist()
        final_status = run_data.get("status", "completed")
        run_record = dict(run_data)
        run_record["status"] = "in_progress"
        self.save_run(conn, run_record)
        for page in pages_data:
            self.save_page(conn, page)
        for line in lines_data:
            self.save_line(conn, line)
        if finalize:
            conn.execute("UPDATE material_ocr_runs SET status = ? WHERE id = ?;", (final_status, run_data["id"]))
        return run_data["id"]

    def get_runs_by_document(self, document_id: str) -> list[dict[str, Any]]:
        """
        Lists all OCR processing runs for a given document, ordered by created_at DESC.
        """
        self.ensure_tables_exist()
        conn = self.db.get_connection()
        query = """
        SELECT id, document_id, source_document_sha256, engine, engine_version,
               os_version, dpi, recognition_level, languages, uses_language_correction,
               status, total_pages, pages_with_text, total_lines, duration_ms,
               peak_rss_bytes, created_at, started_at, completed_at, error_message
        FROM material_ocr_runs
        WHERE document_id = ?
        ORDER BY created_at DESC;
        """
        try:
            cursor = conn.execute(query, (document_id,))
            rows = cursor.fetchall()
            return [dict(row) for row in rows]
        except sqlite3.OperationalError as e:
            if "no such table: material_ocr" in str(e):
                raise OCRStorageUnavailableError(
                    "OCR storage tables do not exist. Required database migration 005 has not been applied."
                ) from e
            raise

    def get_run_by_id(self, run_id: str, include_pages: bool = False) -> dict[str, Any] | None:
        """
        Retrieves a single OCR run record by ID, optionally attaching pages summary.
        """
        self.ensure_tables_exist()
        conn = self.db.get_connection()
        query = """
        SELECT id, document_id, source_document_sha256, engine, engine_version,
               os_version, dpi, recognition_level, languages, uses_language_correction,
               status, total_pages, pages_with_text, total_lines, duration_ms,
               peak_rss_bytes, created_at, started_at, completed_at, error_message
        FROM material_ocr_runs
        WHERE id = ?;
        """
        try:
            cursor = conn.execute(query, (run_id,))
            row = cursor.fetchone()
            if not row:
                return None

            run_dict = dict(row)
            if include_pages:
                run_dict["pages"] = self.get_pages_by_run_id(run_id)
            return run_dict
        except sqlite3.OperationalError as e:
            if "no such table: material_ocr" in str(e):
                raise OCRStorageUnavailableError(
                    "OCR storage tables do not exist. Required database migration 005 has not been applied."
                ) from e
            raise

    def get_pages_by_run_id(self, run_id: str) -> list[dict[str, Any]]:
        """
        Retrieves all pages for an OCR run, ordered sequentially by page_number ASC.
        """
        self.ensure_tables_exist()
        conn = self.db.get_connection()
        query = """
        SELECT id, ocr_run_id, page_number, width, height, status,
               raw_text, line_count, render_time_ms, recognize_time_ms, error_message
        FROM material_ocr_pages
        WHERE ocr_run_id = ?
        ORDER BY page_number ASC;
        """
        try:
            cursor = conn.execute(query, (run_id,))
            rows = cursor.fetchall()
            return [dict(row) for row in rows]
        except sqlite3.OperationalError as e:
            if "no such table: material_ocr" in str(e):
                raise OCRStorageUnavailableError(
                    "OCR storage tables do not exist. Required database migration 005 has not been applied."
                ) from e
            raise

    def get_page_by_number(
        self,
        run_id: str,
        page_number: int,
        include_lines: bool = True
    ) -> dict[str, Any] | None:
        """
        Retrieves an individual page by run_id and page_number, optionally attaching recognized lines.
        """
        self.ensure_tables_exist()
        conn = self.db.get_connection()
        query = """
        SELECT id, ocr_run_id, page_number, width, height, status,
               raw_text, line_count, render_time_ms, recognize_time_ms, error_message
        FROM material_ocr_pages
        WHERE ocr_run_id = ? AND page_number = ?;
        """
        try:
            cursor = conn.execute(query, (run_id, page_number))
            row = cursor.fetchone()
            if not row:
                return None

            page_dict = dict(row)
            if include_lines:
                page_dict["lines"] = self.get_lines_by_page_id(page_dict["id"])
            return page_dict
        except sqlite3.OperationalError as e:
            if "no such table: material_ocr" in str(e):
                raise OCRStorageUnavailableError(
                    "OCR storage tables do not exist. Required database migration 005 has not been applied."
                ) from e
            raise

    def get_lines_by_page_id(self, page_id: str) -> list[dict[str, Any]]:
        """
        Retrieves all lines for a given page, ordered sequentially by line_number ASC.
        Preserves lower-left bounding box coordinates in [0, 1].
        """
        self.ensure_tables_exist()
        conn = self.db.get_connection()
        query = """
        SELECT id, ocr_page_id, line_number, text, confidence,
               box_x, box_y, box_width, box_height
        FROM material_ocr_lines
        WHERE ocr_page_id = ?
        ORDER BY line_number ASC;
        """
        try:
            cursor = conn.execute(query, (page_id,))
            rows = cursor.fetchall()
            return [dict(row) for row in rows]
        except sqlite3.OperationalError as e:
            if "no such table: material_ocr" in str(e):
                raise OCRStorageUnavailableError(
                    "OCR storage tables do not exist. Required database migration 005 has not been applied."
                ) from e
            raise

    def count_runs(self, document_id: str | None = None) -> int:
        """Counts total stored OCR runs, optionally filtered by document_id."""
        self.ensure_tables_exist()
        conn = self.db.get_connection()
        if document_id:
            query = "SELECT COUNT(*) FROM material_ocr_runs WHERE document_id = ?;"
            params = (document_id,)
        else:
            query = "SELECT COUNT(*) FROM material_ocr_runs;"
            params = ()
        try:
            cursor = conn.execute(query, params)
            return cursor.fetchone()[0]
        except sqlite3.OperationalError as e:
            if "no such table: material_ocr" in str(e):
                raise OCRStorageUnavailableError(
                    "OCR storage tables do not exist. Required database migration 005 has not been applied."
                ) from e
            raise

    # Aliases for convenience
    get_runs_for_document = get_runs_by_document
    get_page = get_page_by_number
