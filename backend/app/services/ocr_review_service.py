import logging
import sqlite3
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional
from uuid import uuid4

from app.database.connection import Database, db as default_db
from app.database.repositories.documents import DocumentsRepository
from app.database.repositories.ocr import OCRRepository, OCRStorageUnavailableError
from app.database.repositories.ocr_regions import OCRRegionRepository, OCRRegionsStorageUnavailableError
from app.services.content_classifier import AcademicContentClassifier
from app.services.specialized_content import (
    CodeRecognitionHandler,
    MathRecognitionHandler,
    DiagramRecognitionHandler,
    HandwritingHandler
)

logger = logging.getLogger("practicego.ocr_review_service")

class OCRReviewError(Exception):
    pass

class OCRReviewNotFoundError(OCRReviewError):
    pass

class OCRReviewValidationError(OCRReviewError):
    pass

class OCRReviewService:
    """
    Coordinates OCR review workspace operations, side-by-side inspection,
    student corrections, and effective text assembly for syllabus extraction.
    """
    def __init__(self, database: Database = default_db):
        self.db = database
        self.ocr_repo = OCRRepository(database)
        self.region_repo = OCRRegionRepository(database)
        self.docs_repo = DocumentsRepository(database)

    def get_document_review_summary(self, document_id: str) -> Dict[str, Any]:
        """
        Retrieves top-level document review status, latest OCR run details,
        and student review progress.
        """
        doc = self.docs_repo.get_by_id(document_id)
        if not doc:
            raise OCRReviewNotFoundError(f"Study material document '{document_id}' not found.")

        self.ocr_repo.ensure_tables_exist()
        runs = self.ocr_repo.get_runs_by_document(document_id)
        if not runs:
            return {
                "document_id": document_id,
                "has_ocr_run": False,
                "latest_run": None,
                "review_progress": None,
                "pages": []
            }

        latest_run = runs[0]
        run_id = latest_run["id"]

        # Check if region tables exist
        if self.region_repo.tables_exist():
            progress = self.region_repo.get_review_progress(run_id)
            all_regions = self.region_repo.get_all_regions_for_run(run_id)
        else:
            progress = {
                "total_regions": 0,
                "pending_count": 0,
                "accepted_count": 0,
                "edited_count": 0,
                "unreadable_count": 0,
                "incorrect_classification_count": 0,
                "is_review_complete": False
            }
            all_regions = []

        # Group region counts by page
        page_region_map: Dict[int, List[Dict[str, Any]]] = {}
        for r in all_regions:
            p_num = r["page_number"]
            if p_num not in page_region_map:
                page_region_map[p_num] = []
            page_region_map[p_num].append(r)

        pages_summary = []
        for p_num in range(1, latest_run["total_pages"] + 1):
            p_regions = page_region_map.get(p_num, [])
            pages_summary.append({
                "page_number": p_num,
                "region_count": len(p_regions),
                "has_unreviewed": any(r.get("review_status") == "pending" for r in p_regions),
                "has_handwriting": any("handwritten_text" in [r.get("primary_type")] + r.get("secondary_types", []) for r in p_regions),
                "has_code": any("code" in [r.get("primary_type")] + r.get("secondary_types", []) for r in p_regions),
                "has_math": any("mathematical_notation" in [r.get("primary_type")] + r.get("secondary_types", []) for r in p_regions),
                "has_diagram": any("diagram_or_graph" in [r.get("primary_type")] + r.get("secondary_types", []) for r in p_regions)
            })

        return {
            "document_id": document_id,
            "has_ocr_run": True,
            "latest_run": latest_run,
            "review_progress": progress,
            "pages": pages_summary
        }

    def get_page_review_detail(self, document_id: str, page_number: int) -> Dict[str, Any]:
        """
        Retrieves detailed review data for an individual page:
        - Image URL reference
        - Clustered regions with classifications and specialized content analysis
        - Current effective text (original vs student-confirmed)
        """
        doc = self.docs_repo.get_by_id(document_id)
        if not doc:
            raise OCRReviewNotFoundError(f"Document '{document_id}' not found.")

        self.ocr_repo.ensure_tables_exist()
        runs = self.ocr_repo.get_runs_by_document(document_id)
        if not runs:
            raise OCRReviewNotFoundError(f"No OCR run found for document '{document_id}'.")

        latest_run = runs[0]
        run_id = latest_run["id"]

        page_data = self.ocr_repo.get_page_by_number(run_id, page_number, include_lines=True)
        if not page_data:
            raise OCRReviewNotFoundError(f"Page {page_number} for OCR run '{run_id}' not found.")

        # Load regions
        if self.region_repo.tables_exist():
            regions = self.region_repo.get_regions_for_page(run_id, page_number)
        else:
            regions = []

        # Enrich regions with specialized handler analysis
        enriched_regions = []
        for r in regions:
            r_dict = dict(r)
            p_type = r_dict["effective_classification"]
            text = r_dict["effective_text"]

            specialized_info: Dict[str, Any] = {}
            if p_type == "code" or "code" in r_dict.get("secondary_types", []):
                specialized_info["code"] = CodeRecognitionHandler.analyze_code_region(text, [])
            if p_type == "mathematical_notation" or "mathematical_notation" in r_dict.get("secondary_types", []):
                specialized_info["math"] = MathRecognitionHandler.analyze_math_region(text)
            if p_type == "diagram_or_graph" or "diagram_or_graph" in r_dict.get("secondary_types", []):
                specialized_info["diagram"] = DiagramRecognitionHandler.analyze_diagram_region(r_dict)
            if p_type == "handwritten_text" or "handwritten_text" in r_dict.get("secondary_types", []):
                specialized_info["handwriting"] = HandwritingHandler.analyze_handwriting_region(r_dict)

            r_dict["specialized_analysis"] = specialized_info
            enriched_regions.append(r_dict)

        return {
            "document_id": document_id,
            "ocr_run_id": run_id,
            "page_number": page_number,
            "page_width": page_data["width"],
            "page_height": page_data["height"],
            "page_status": page_data["status"],
            "raw_text": page_data["raw_text"],
            "line_count": page_data["line_count"],
            "regions": enriched_regions,
            "page_image_url": f"/api/v1/materials/{document_id}/pages/{page_number}/image"
        }

    def record_correction(
        self,
        document_id: str,
        region_id: str,
        action: str,
        corrected_text: Optional[str] = None,
        corrected_classification: Optional[str] = None,
        notes: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Records a student correction or acceptance for an academic region.
        Never modifies raw OCR records.
        """
        valid_actions = {'accept', 'edit', 'mark_unreadable', 'mark_incorrect_classification'}
        if action not in valid_actions:
            raise OCRReviewValidationError(f"Invalid action '{action}'. Must be one of: {sorted(list(valid_actions))}")

        self.region_repo.ensure_tables_exist()
        region = self.region_repo.get_region_by_id(region_id)
        if not region:
            raise OCRReviewNotFoundError(f"Academic region '{region_id}' not found.")

        now_iso = datetime.now(timezone.utc).isoformat()
        original_text = region["raw_text"]
        original_class = region["primary_type"]

        effective_text = corrected_text if (action == 'edit' and corrected_text is not None) else (
            "[UNREADABLE]" if action == 'mark_unreadable' else original_text
        )

        correction_data = {
            "id": f"corr_{uuid4().hex[:16]}",
            "region_id": region_id,
            "ocr_run_id": region["ocr_run_id"],
            "page_number": region["page_number"],
            "action": action,
            "original_text": original_text,
            "corrected_text": effective_text,
            "original_classification": original_class,
            "corrected_classification": corrected_classification if action == 'mark_incorrect_classification' else None,
            "notes": notes,
            "created_at": now_iso,
            "updated_at": now_iso
        }

        conn = self.db.get_connection()
        with conn:
            self.region_repo.record_correction(conn, correction_data)

        logger.info(
            "Recorded student correction on region %s (action=%s, page=%d)",
            region_id, action, region["page_number"]
        )
        return correction_data

    def get_region_history(self, region_id: str) -> List[Dict[str, Any]]:
        """
        Retrieves the complete historical audit log of student reviews/corrections for a region.
        """
        return self.region_repo.get_corrections_for_region(region_id)

    def get_effective_chunks_for_document(self, document_id: str) -> List[Dict[str, Any]]:
        """
        Generates structured page chunks using effective OCR and student-confirmed
        corrected text for syllabus parsing.
        """
        if not self.ocr_repo.tables_exist():
            return []

        runs = self.ocr_repo.get_runs_by_document(document_id)
        if not runs:
            return []

        # Map page numbers to actual persisted document_chunks IDs if available
        conn = self.db.get_connection()
        chunk_rows = conn.execute(
            "SELECT id, page_number FROM document_chunks WHERE document_id = ?;",
            (document_id,)
        ).fetchall()
        real_chunk_id_by_page = {r["page_number"]: r["id"] for r in chunk_rows}

        run_id = runs[0]["id"]
        if not self.region_repo.tables_exist():
            # If region tables not present, use raw page texts from Migration 005
            pages = self.ocr_repo.get_pages_by_run_id(run_id)
            return [
                {
                    "id": real_chunk_id_by_page.get(p["page_number"], f"chunk_ocr_p{p['page_number']}"),
                    "page_number": p["page_number"],
                    "content": p.get("raw_text", "")
                }
                for p in pages
                if p.get("raw_text", "").strip()
            ]

        regions = self.region_repo.get_all_regions_for_run(run_id)
        page_texts: Dict[int, List[str]] = {}
        for r in regions:
            p_num = r["page_number"]
            if p_num not in page_texts:
                page_texts[p_num] = []
            txt = r.get("effective_text", "").strip()
            if txt and txt != "[UNREADABLE]":
                page_texts[p_num].append(txt)

        chunks = []
        for p_num in sorted(page_texts.keys()):
            content = "\n\n".join(page_texts[p_num]).strip()
            if content:
                chunks.append({
                    "id": real_chunk_id_by_page.get(p_num, f"chunk_ocr_p{p_num}"),
                    "page_number": p_num,
                    "content": content
                })
        return chunks

    def get_effective_document_text(self, document_id: str) -> str:
        """
        Reconstructs the full document text by combining student-confirmed corrections
        with raw OCR text and original text chunks.
        """
        runs = self.ocr_repo.get_runs_by_document(document_id)
        if not runs or not self.region_repo.tables_exist():
            # Fall back to document chunks
            doc = self.docs_repo.get_by_id(document_id, include_chunks=True)
            if doc and doc.get("chunks"):
                return "\n\n".join(c["content"] for c in doc["chunks"])
            return doc.get("extracted_text", "") if doc else ""

        run_id = runs[0]["id"]
        regions = self.region_repo.get_all_regions_for_run(run_id)
        if not regions:
            doc = self.docs_repo.get_by_id(document_id, include_chunks=True)
            if doc and doc.get("chunks"):
                return "\n\n".join(c["content"] for c in doc["chunks"])
            return doc.get("extracted_text", "") if doc else ""

        # Assemble effective text sequentially page by page, region by region
        page_texts: Dict[int, List[str]] = {}
        for r in regions:
            p_num = r["page_number"]
            if p_num not in page_texts:
                page_texts[p_num] = []
            txt = r.get("effective_text", "").strip()
            if txt and txt != "[UNREADABLE]":
                page_texts[p_num].append(txt)

        assembled_pages = []
        for p_num in sorted(page_texts.keys()):
            p_str = f"--- Page {p_num} ---\n" + "\n\n".join(page_texts[p_num])
            assembled_pages.append(p_str)

        return "\n\n".join(assembled_pages)

ocr_review_service = OCRReviewService()
