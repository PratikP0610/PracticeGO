import json
import logging
import sqlite3
from typing import Any, List, Dict, Optional
from app.database.connection import Database

logger = logging.getLogger("practicego.ocr_regions_repo")

class OCRRegionsStorageUnavailableError(Exception):
    """Raised when material_ocr_regions or material_ocr_corrections tables do not exist (Migration 006 pending)."""
    pass

class OCRRegionRepository:
    """
    Repository for storing and querying academic content regions,
    region-line associations, and student correction records.
    """
    def __init__(self, db: Database):
        self.db = db

    def tables_exist(self) -> bool:
        """Checks whether the material_ocr_regions and corrections tables exist."""
        try:
            conn = self.db.get_connection()
            cursor = conn.execute(
                "SELECT count(*) FROM sqlite_master WHERE type='table' AND name IN ('material_ocr_regions', 'material_ocr_corrections');"
            )
            return cursor.fetchone()[0] == 2
        except Exception:
            return False

    def ensure_tables_exist(self) -> None:
        if not self.tables_exist():
            raise OCRRegionsStorageUnavailableError(
                "Academic content region tables do not exist. Required database migration 006 has not been applied."
            )

    def save_regions(self, conn: sqlite3.Connection, regions: List[Dict[str, Any]]) -> None:
        """
        Inserts academic content regions and their line links within an existing transaction.
        """
        region_query = """
        INSERT INTO material_ocr_regions (
            id, ocr_run_id, page_number, region_index, primary_type,
            secondary_types_json, box_x, box_y, box_width, box_height,
            confidence_signals_json, raw_text, line_count, review_status, created_at
        ) VALUES (
            ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
        );
        """
        line_link_query = """
        INSERT INTO material_ocr_region_lines (region_id, line_id)
        VALUES (?, ?);
        """

        for r in regions:
            sec_types = json.dumps(r.get("secondary_types", []))
            signals = json.dumps(r.get("confidence_signals", {}))

            conn.execute(region_query, (
                r["id"],
                r["ocr_run_id"],
                r["page_number"],
                r["region_index"],
                r["primary_type"],
                sec_types,
                r["box_x"],
                r["box_y"],
                r["box_width"],
                r["box_height"],
                signals,
                r.get("raw_text", ""),
                r.get("line_count", 0),
                r.get("review_status", "pending"),
                r["created_at"]
            ))

            for line_id in r.get("line_ids", []):
                if line_id:
                    conn.execute(line_link_query, (r["id"], line_id))

    def get_regions_for_page(self, run_id: str, page_number: int) -> List[Dict[str, Any]]:
        """
        Retrieves all classified regions for a page, with latest correction data if present.
        """
        self.ensure_tables_exist()
        conn = self.db.get_connection()
        query = """
        SELECT r.*,
               c.corrected_text,
               c.corrected_classification,
               c.action as correction_action,
               c.updated_at as correction_updated_at
        FROM material_ocr_regions r
        LEFT JOIN (
            SELECT region_id, corrected_text, corrected_classification, action, updated_at,
                   ROW_NUMBER() OVER (PARTITION BY region_id ORDER BY created_at DESC, id DESC) as rn
            FROM material_ocr_corrections
        ) c ON r.id = c.region_id AND c.rn = 1
        WHERE r.ocr_run_id = ? AND r.page_number = ?
        ORDER BY r.region_index ASC;
        """
        cursor = conn.execute(query, (run_id, page_number))
        rows = cursor.fetchall()

        results = []
        for row in rows:
            d = dict(row)
            d["secondary_types"] = json.loads(d.pop("secondary_types_json") or "[]")
            d["confidence_signals"] = json.loads(d.pop("confidence_signals_json") or "{}")
            # If student edited text, expose effective_text
            d["effective_text"] = d.get("corrected_text") if d.get("corrected_text") else d.get("raw_text", "")
            d["effective_classification"] = d.get("corrected_classification") if d.get("corrected_classification") else d.get("primary_type")
            results.append(d)
        return results

    def get_all_regions_for_run(self, run_id: str) -> List[Dict[str, Any]]:
        """Retrieves all regions across all pages for a given OCR run."""
        self.ensure_tables_exist()
        conn = self.db.get_connection()
        query = """
        SELECT r.*,
               c.corrected_text,
               c.corrected_classification,
               c.action as correction_action
        FROM material_ocr_regions r
        LEFT JOIN (
            SELECT region_id, corrected_text, corrected_classification, action,
                   ROW_NUMBER() OVER (PARTITION BY region_id ORDER BY created_at DESC, id DESC) as rn
            FROM material_ocr_corrections
        ) c ON r.id = c.region_id AND c.rn = 1
        WHERE r.ocr_run_id = ?
        ORDER BY r.page_number ASC, r.region_index ASC;
        """
        cursor = conn.execute(query, (run_id,))
        results = []
        for row in cursor.fetchall():
            d = dict(row)
            d["secondary_types"] = json.loads(d.pop("secondary_types_json") or "[]")
            d["confidence_signals"] = json.loads(d.pop("confidence_signals_json") or "{}")
            d["effective_text"] = d.get("corrected_text") if d.get("corrected_text") else d.get("raw_text", "")
            d["effective_classification"] = d.get("corrected_classification") if d.get("corrected_classification") else d.get("primary_type")
            results.append(d)
        return results

    def get_corrections_for_region(self, region_id: str) -> List[Dict[str, Any]]:
        """Retrieves complete chronological audit history of corrections for a given region."""
        self.ensure_tables_exist()
        conn = self.db.get_connection()
        query = """
        SELECT id, region_id, ocr_run_id, page_number, action, original_text,
               corrected_text, original_classification, corrected_classification,
               notes, created_at, updated_at
        FROM material_ocr_corrections
        WHERE region_id = ?
        ORDER BY created_at ASC, id ASC;
        """
        cursor = conn.execute(query, (region_id,))
        return [dict(row) for row in cursor.fetchall()]

    def get_region_by_id(self, region_id: str) -> Optional[Dict[str, Any]]:
        """Retrieves a single region by ID."""
        self.ensure_tables_exist()
        conn = self.db.get_connection()
        cursor = conn.execute("SELECT * FROM material_ocr_regions WHERE id = ?;", (region_id,))
        row = cursor.fetchone()
        if not row:
            return None
        d = dict(row)
        d["secondary_types"] = json.loads(d.pop("secondary_types_json") or "[]")
        d["confidence_signals"] = json.loads(d.pop("confidence_signals_json") or "{}")
        return d

    def record_correction(self, conn: sqlite3.Connection, correction: Dict[str, Any]) -> None:
        """
        Records a student review/correction action in material_ocr_corrections
        and updates the region review_status. Never mutates raw OCR text.
        """
        insert_correction_query = """
        INSERT INTO material_ocr_corrections (
            id, region_id, ocr_run_id, page_number, action, original_text,
            corrected_text, original_classification, corrected_classification,
            notes, created_at, updated_at
        ) VALUES (
            ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
        );
        """

        conn.execute(insert_correction_query, (
            correction["id"],
            correction["region_id"],
            correction["ocr_run_id"],
            correction["page_number"],
            correction["action"],
            correction["original_text"],
            correction["corrected_text"],
            correction["original_classification"],
            correction.get("corrected_classification"),
            correction.get("notes"),
            correction["created_at"],
            correction["updated_at"]
        ))

        # Update region review_status
        status_map = {
            'accept': 'accepted',
            'edit': 'edited',
            'mark_unreadable': 'unreadable',
            'mark_incorrect_classification': 'incorrect_classification'
        }
        new_status = status_map.get(correction["action"], "pending")

        conn.execute(
            "UPDATE material_ocr_regions SET review_status = ? WHERE id = ?;",
            (new_status, correction["region_id"])
        )

    def get_review_progress(self, run_id: str) -> Dict[str, Any]:
        """
        Returns review statistics for an OCR run.
        """
        self.ensure_tables_exist()
        conn = self.db.get_connection()
        query = """
        SELECT
            count(*) as total_regions,
            sum(CASE WHEN review_status = 'pending' THEN 1 ELSE 0 END) as pending_count,
            sum(CASE WHEN review_status = 'accepted' THEN 1 ELSE 0 END) as accepted_count,
            sum(CASE WHEN review_status = 'edited' THEN 1 ELSE 0 END) as edited_count,
            sum(CASE WHEN review_status = 'unreadable' THEN 1 ELSE 0 END) as unreadable_count,
            sum(CASE WHEN review_status = 'incorrect_classification' THEN 1 ELSE 0 END) as incorrect_classification_count
        FROM material_ocr_regions
        WHERE ocr_run_id = ?;
        """
        cursor = conn.execute(query, (run_id,))
        row = cursor.fetchone()
        if not row or row["total_regions"] == 0:
            return {
                "total_regions": 0,
                "pending_count": 0,
                "accepted_count": 0,
                "edited_count": 0,
                "unreadable_count": 0,
                "incorrect_classification_count": 0,
                "is_review_complete": False
            }

        total = row["total_regions"]
        pending = row["pending_count"] or 0
        return {
            "total_regions": total,
            "pending_count": pending,
            "accepted_count": row["accepted_count"] or 0,
            "edited_count": row["edited_count"] or 0,
            "unreadable_count": row["unreadable_count"] or 0,
            "incorrect_classification_count": row["incorrect_classification_count"] or 0,
            "is_review_complete": (pending == 0)
        }

