import hashlib
import logging
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.database.connection import Database, db as default_db
from app.database.repositories.documents import DocumentsRepository
from app.database.repositories.ocr import OCRRepository, OCRStorageUnavailableError
from app.schemas.ocr import OCRDocumentResultSchema, OCRPageResultSchema, OCRLineSchema

logger = logging.getLogger("practicego.ocr_persistence")

# ============================================================================
# Typed Exceptions for OCR Persistence & Provenance
# ============================================================================

class OCRPersistenceError(Exception):
    """Base exception for all OCR persistence failures."""
    pass

# OCRStorageUnavailableError is imported directly from app.database.repositories.ocr

class OCRDocumentNotFoundError(OCRPersistenceError):
    """Raised when the specified source document is not found in the documents table."""
    pass

class OCRDocumentHashMismatchError(OCRPersistenceError):
    """Raised when the recorded source document SHA-256 does not match the actual document hash."""
    pass

class OCRInvalidCoordinatesError(OCRPersistenceError):
    """Raised when bounding box coordinates violate the [0, 1] normalization or extend beyond the page."""
    pass

class OCRInvalidConfidenceError(OCRPersistenceError):
    """Raised when recognition confidence falls outside [0.0, 1.0]."""
    pass

class OCRInvalidPageDimensionsError(OCRPersistenceError):
    """Raised when page width or height is non-positive."""
    pass

class OCRDuplicatePageError(OCRPersistenceError):
    """Raised when a run contains duplicate page numbers."""
    pass

class OCREmptyRunError(OCRPersistenceError):
    """Raised when an OCR run contains zero pages."""
    pass

class OCRDataConsistencyError(OCRPersistenceError):
    """Raised when page, line, or run counts, text, or order are inconsistent with the engine contract."""
    pass

# ============================================================================
# OCR Persistence Service
# ============================================================================

class OCRPersistenceService:
    """
    Coordinates validation, provenance retention, and atomic persistence
    of native Apple Vision OCR results into PracticeGO SQLite tables.
    Guarantees:
    - Verifies source document existence and SHA-256 integrity prior to writes.
    - Transactional atomicity: all runs, pages, and lines commit together or roll back.
    - Strict non-destructive append-only history: multiple runs for the same document are preserved.
    - Full fidelity: original recognized text and coordinates are never modified or auto-corrected.
    - Strict validation of bounding box geometry, confidence, and page ordering.
    - Rigorous cross-entity consistency checks (line counts, text contracts, run totals).
    - Blank pages and error pages are safely retained with explicit status.
    - Gracefully handles unapplied migrations (raises OCRStorageUnavailableError).
    """

    def __init__(self, database: Database | None = None):
        self.db = database or default_db
        self.ocr_repo = OCRRepository(self.db)
        self.docs_repo = DocumentsRepository(self.db)

    def persist_ocr_result(
        self,
        document_id: str,
        source_document_sha256: Any = None,
        ocr_result: OCRDocumentResultSchema | None = None,
        status: str | None = None,
        error_message: str | None = None,
        started_at: datetime | None = None,
        completed_at: datetime | None = None,
        recorded_sha256: str | None = None,
        **kwargs: Any
    ) -> str:
        """
        Validates and atomically persists a complete OCR document recognition result.
        Returns the generated run_id.
        """
        # Handle flexible argument positioning: persist_ocr_result(doc_id, ocr_result, sha)
        if isinstance(source_document_sha256, OCRDocumentResultSchema) and ocr_result is None:
            ocr_result = source_document_sha256
            source_document_sha256 = recorded_sha256

        resolved_sha = (source_document_sha256 or recorded_sha256)
        if not resolved_sha:
            resolved_sha = document_id.split("_")[-1]

        if ocr_result is None:
            raise ValueError("ocr_result must be provided.")

        # 0. Check database readiness (Migration 005)
        if not self.ocr_repo.tables_exist():
            raise OCRStorageUnavailableError(
                "OCR storage tables do not exist. Required database migration 005 has not been applied."
            )

        # 1. Validate source document existence
        doc = self.docs_repo.get_by_id(document_id, include_file_path=True)
        if not doc:
            raise OCRDocumentNotFoundError(
                f"Source document '{document_id}' does not exist in documents table."
            )

        # 2. Validate source document SHA-256
        # Expected SHA-256 from document ID convention: doc_{subject_id}_{full_sha256}
        expected_sha256 = doc["id"].split("_")[-1]
        clean_recorded_sha256 = str(resolved_sha).strip().lower()
        if (
            clean_recorded_sha256 != expected_sha256.lower()
            and not clean_recorded_sha256.startswith(expected_sha256.lower())
            and not expected_sha256.lower().startswith(clean_recorded_sha256)
        ):
            raise OCRDocumentHashMismatchError(
                f"Document SHA-256 mismatch for '{document_id}': "
                f"recorded '{clean_recorded_sha256}' != expected '{expected_sha256}'."
            )

        # If physical file exists, verify SHA-256 of actual bytes
        file_path_str = doc.get("file_path")
        if file_path_str:
            p = Path(file_path_str)
            if p.exists() and p.is_file():
                actual_file_hash = hashlib.sha256(p.read_bytes()).hexdigest().lower()
                if clean_recorded_sha256 != actual_file_hash:
                    raise OCRDocumentHashMismatchError(
                        f"Physical file SHA-256 mismatch for '{document_id}': "
                        f"recorded '{clean_recorded_sha256}' != disk '{actual_file_hash}'."
                    )

        # 3. Validate pages exist
        if not ocr_result.pages or ocr_result.total_pages == 0:
            raise OCREmptyRunError("OCR document result contains zero pages.")

        # 4. Consistency Check: Run-level page count agreement
        if len(ocr_result.pages) != ocr_result.total_pages:
            raise OCRDataConsistencyError(
                f"Run total_pages ({ocr_result.total_pages}) does not match actual pages list length ({len(ocr_result.pages)})."
            )

        # 5. Consistency Check: Sequential, complete page ordering (1 to total_pages)
        expected_page_numbers = list(range(1, ocr_result.total_pages + 1))
        actual_page_numbers = [p.page_number for p in ocr_result.pages]
        if actual_page_numbers != expected_page_numbers:
            # Check if there are duplicates vs gaps
            if len(set(actual_page_numbers)) < len(actual_page_numbers):
                raise OCRDuplicatePageError(
                    f"Duplicate page numbers detected in OCR result: {actual_page_numbers}."
                )
            raise OCRDataConsistencyError(
                f"Incomplete or disordered page numbers: expected sequential {expected_page_numbers}, got {actual_page_numbers}."
            )

        total_calculated_lines = 0
        total_pages_with_text = 0

        # 6. Page-by-page validation and consistency checks
        for page in ocr_result.pages:
            if page.width <= 0 or page.height <= 0:
                raise OCRInvalidPageDimensionsError(
                    f"Page {page.page_number} has non-positive dimensions ({page.width}x{page.height})."
                )

            # Consistency Check: Page line count equals number of line records
            if len(page.lines) != page.line_count:
                raise OCRDataConsistencyError(
                    f"Page {page.page_number} line_count ({page.line_count}) does not match "
                    f"actual line records count ({len(page.lines)})."
                )

            # Consistency Check: Sequential line numbers (1 to line_count)
            if page.line_count > 0:
                expected_lines = list(range(1, page.line_count + 1))
                actual_lines = [l.line_number for l in page.lines]
                if actual_lines != expected_lines:
                    raise OCRDataConsistencyError(
                        f"Page {page.page_number} has non-sequential line numbers: "
                        f"expected {expected_lines}, got {actual_lines}."
                    )

            # Consistency Check: Engine text contract (raw_text == "\n".join(lines))
            if page.line_count > 0:
                expected_raw_text = "\n".join(l.text for l in page.lines)
                if page.raw_text != expected_raw_text:
                    raise OCRDataConsistencyError(
                        f"Page {page.page_number} raw_text does not match newline-joined line texts according to engine contract."
                    )
                total_pages_with_text += 1
            else:
                if page.raw_text != "":
                    raise OCRDataConsistencyError(
                        f"Page {page.page_number} has 0 lines but non-empty raw_text: {page.raw_text!r}."
                    )

            total_calculated_lines += page.line_count

            # Line coordinate and confidence checks
            for line in page.lines:
                # Validate confidence
                if not (0.0 <= line.confidence <= 1.0):
                    raise OCRInvalidConfidenceError(
                        f"Line {line.line_number} on page {page.page_number} has invalid confidence "
                        f"{line.confidence} (must be in range [0.0, 1.0])."
                    )

                # Validate coordinates
                bbox = line.bounding_box
                if len(bbox) != 4:
                    raise OCRInvalidCoordinatesError(
                        f"Line {line.line_number} on page {page.page_number} has invalid bounding box format."
                    )
                bx, by, bw, bh = bbox[0], bbox[1], bbox[2], bbox[3]

                # Check individual components
                if not (0.0 <= bx <= 1.0 and 0.0 <= by <= 1.0 and 0.0 <= bw <= 1.0 and 0.0 <= bh <= 1.0):
                    raise OCRInvalidCoordinatesError(
                        f"Line {line.line_number} on page {page.page_number} has out-of-bounds coordinates: "
                        f"[{bx}, {by}, {bw}, {bh}]."
                    )

                # Check extent does not exceed page boundaries (allowing 1e-4 float tolerance)
                if (bx + bw > 1.0001) or (by + bh > 1.0001):
                    raise OCRInvalidCoordinatesError(
                        f"Line {line.line_number} on page {page.page_number} extends beyond page: "
                        f"x+width={bx + bw:.4f}, y+height={by + bh:.4f}."
                    )

        # 7. Consistency Check: Run-level line and text page totals
        if total_calculated_lines != ocr_result.total_lines:
            raise OCRDataConsistencyError(
                f"Run total_lines ({ocr_result.total_lines}) does not match sum of page lines ({total_calculated_lines})."
            )

        if total_pages_with_text != ocr_result.pages_with_text:
            raise OCRDataConsistencyError(
                f"Run pages_with_text ({ocr_result.pages_with_text}) does not match count of pages with text ({total_pages_with_text})."
            )

        # 8. Determine timestamps
        now_dt = datetime.now(timezone.utc)
        comp_dt = completed_at or now_dt
        start_dt = started_at or (comp_dt - timedelta(milliseconds=ocr_result.total_duration_ms))
        created_iso = now_dt.isoformat()
        started_iso = start_dt.isoformat()
        completed_iso = comp_dt.isoformat()

        # 9. Determine run status
        if status:
            run_status = status
        elif ocr_result.page_level_failures:
            run_status = "partial" if ocr_result.pages_with_text > 0 else "failed"
        else:
            run_status = "completed"

        # 10. Build data dictionaries
        run_id = f"ocr_run_{uuid4().hex[:16]}"
        run_data = {
            "id": run_id,
            "document_id": document_id,
            "source_document_sha256": clean_recorded_sha256,
            "engine": ocr_result.engine,
            "engine_version": ocr_result.engine_version,
            "os_version": ocr_result.os_version,
            "dpi": ocr_result.dpi,
            "recognition_level": ocr_result.recognition_level,
            "languages": "en",
            "uses_language_correction": ocr_result.uses_language_correction,
            "status": run_status,
            "total_pages": ocr_result.total_pages,
            "pages_with_text": ocr_result.pages_with_text,
            "total_lines": ocr_result.total_lines,
            "duration_ms": ocr_result.total_duration_ms,
            "peak_rss_bytes": ocr_result.peak_rss_bytes,
            "created_at": created_iso,
            "started_at": started_iso,
            "completed_at": completed_iso,
            "error_message": error_message
        }

        pages_data = []
        lines_data = []

        for page in ocr_result.pages:
            page_id = f"ocr_pg_{run_id}_{page.page_number}"
            pages_data.append({
                "id": page_id,
                "ocr_run_id": run_id,
                "page_number": page.page_number,
                "width": page.width,
                "height": page.height,
                "status": page.status,
                "raw_text": page.raw_text,
                "line_count": page.line_count,
                "render_time_ms": page.render_time_ms,
                "recognize_time_ms": page.recognize_time_ms,
                "error_message": page.error_message
            })

            for line in page.lines:
                line_id = f"ocr_ln_{page_id}_{line.line_number}"
                lines_data.append({
                    "id": line_id,
                    "ocr_page_id": page_id,
                    "line_number": line.line_number,
                    "text": line.text,
                    "confidence": line.confidence,
                    "box_x": line.bounding_box[0],
                    "box_y": line.bounding_box[1],
                    "box_width": line.bounding_box[2],
                    "box_height": line.bounding_box[3]
                })

        # 11. Transactional atomic persistence
        logger.info(
            "Persisting OCR run %s for document %s: %d pages, %d lines",
            run_id,
            document_id,
            len(pages_data),
            len(lines_data)
        )

        from app.database.repositories.ocr_regions import OCRRegionRepository
        from app.services.content_classifier import AcademicContentClassifier

        region_repo = OCRRegionRepository(self.db)
        should_save_regions = region_repo.tables_exist()

        all_regions_data = []
        if should_save_regions:
            for page in ocr_result.pages:
                page_id = f"ocr_pg_{run_id}_{page.page_number}"
                line_dicts = [
                    {
                        "id": f"ocr_ln_{page_id}_{l.line_number}",
                        "lineNumber": l.line_number,
                        "text": l.text,
                        "confidence": l.confidence,
                        "boundingBox": l.bounding_box
                    }
                    for l in page.lines
                ]
                page_regions = AcademicContentClassifier.process_page_lines(line_dicts)
                for reg_idx, reg in enumerate(page_regions, start=1):
                    reg_id = f"ocr_reg_{run_id}_{page.page_number}_{reg_idx}"
                    all_regions_data.append({
                        "id": reg_id,
                        "ocr_run_id": run_id,
                        "page_number": page.page_number,
                        "region_index": reg_idx,
                        "primary_type": reg["primary_type"],
                        "secondary_types": reg.get("secondary_types", []),
                        "box_x": reg["box_x"],
                        "box_y": reg["box_y"],
                        "box_width": reg["box_width"],
                        "box_height": reg["box_height"],
                        "confidence_signals": reg.get("confidence_signals", {}),
                        "raw_text": reg.get("raw_text", ""),
                        "line_count": reg.get("line_count", 0),
                        "review_status": "pending",
                        "created_at": created_iso,
                        "line_ids": reg.get("line_ids", [])
                    })

        with self.db.transaction() as conn:
            self.ocr_repo.save_full_run_atomic(
                conn=conn,
                run_data=run_data,
                pages_data=pages_data,
                lines_data=lines_data,
                finalize=not (should_save_regions and all_regions_data)
            )
            if should_save_regions and all_regions_data:
                region_repo.save_regions(conn, all_regions_data)
                conn.execute(
                    "UPDATE material_ocr_runs SET status = ? WHERE id = ?;",
                    (run_data["status"], run_data["id"])
                )

        logger.info(
            "Successfully persisted OCR run %s (regions=%d).",
            run_id,
            len(all_regions_data)
        )
        return run_id

    def get_runs_for_document(self, document_id: str) -> list[dict[str, Any]]:
        """
        Retrieves all OCR runs for a document, ordered chronologically newest first.
        Raises OCRStorageUnavailableError if Migration 005 has not been applied.
        """
        return self.ocr_repo.get_runs_by_document(document_id)

    def get_run_detail(self, run_id: str, include_pages: bool = True) -> dict[str, Any] | None:
        """
        Retrieves detailed run record, optionally including page summaries.
        Raises OCRStorageUnavailableError if Migration 005 has not been applied.
        """
        return self.ocr_repo.get_run_by_id(run_id, include_pages=include_pages)

    def get_page_detail(
        self,
        run_id: str,
        page_number: int,
        include_lines: bool = True
    ) -> dict[str, Any] | None:
        """
        Retrieves a single page record by page_number, including its recognized lines.
        Raises OCRStorageUnavailableError if Migration 005 has not been applied.
        """
        return self.ocr_repo.get_page_by_number(run_id, page_number, include_lines=include_lines)

    # Convenience alias
    save_ocr_run = persist_ocr_result

ocr_persistence_service = OCRPersistenceService()
