import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
import time
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.database.connection import Database
from app.database.migrations.runner import MigrationRunner
from app.database.repositories.documents import DocumentsRepository
from app.database.repositories.ocr import OCRRepository
from app.database.repositories.ocr_regions import OCRRegionRepository, OCRRegionsStorageUnavailableError
from app.services.content_classifier import AcademicContentClassifier
from app.services.specialized_content import (
    CodeRecognitionHandler,
    MathRecognitionHandler,
    DiagramRecognitionHandler,
    HandwritingHandler
)
from app.services.page_image_service import PageImageService, DocumentNotFoundError
from app.services.ocr_persistence import OCRPersistenceService
from app.services.ocr_review_service import OCRReviewService
from app.schemas.ocr import OCRDocumentResultSchema, OCRPageResultSchema, OCRLineSchema
from app.main import app

TC2_PATH = Path("/Users/pratikpradeshi/Library/Application Support/PracticeGO/materials/666e58ad4a238c169de31607f8aff7ba2540451e0216b21f8aa86460e8ef4e27_TC_2.pdf")

@pytest.fixture
def disposable_db():
    """Creates a temporary isolated SQLite database with migrations 001 through 006 applied."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test_stage35.sqlite"
        db = Database(db_path)
        runner = MigrationRunner(db)
        runner.run_migrations()
        yield db
        db.close()

def seed_document(db: Database, subject_id: str = "ips", filename: str = "test.pdf", file_path: Path = TC2_PATH, page_count: int = 22) -> tuple[str, str]:
    content = file_path.read_bytes() if file_path.exists() else b"%PDF-1.4 test"
    sha256 = hashlib.sha256(content).hexdigest()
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
        (doc_id, subject_id, filename, str(file_path), len(content), page_count, now_iso)
    )
    conn.commit()
    return doc_id, sha256

# ============================================================================
# 1. Migration 006 Schema & Constraints Verification
# ============================================================================

def test_migration_006_schema_and_constraints(disposable_db):
    """Verifies that Migration 006 tables exist with strict coordinate and enum checks."""
    repo = OCRRegionRepository(disposable_db)
    assert repo.tables_exist() is True

    conn = disposable_db.get_connection()
    # Check tables
    cursor = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'material_ocr_%';")
    tables = {r[0] for r in cursor.fetchall()}
    assert "material_ocr_runs" in tables
    assert "material_ocr_pages" in tables
    assert "material_ocr_lines" in tables
    assert "material_ocr_regions" in tables
    assert "material_ocr_region_lines" in tables
    assert "material_ocr_corrections" in tables

    # Test coordinate boundary constraint on regions
    doc_id, sha256 = seed_document(disposable_db)
    conn.execute(
        """
        INSERT INTO material_ocr_runs (
            id, document_id, source_document_sha256, engine, engine_version,
            os_version, dpi, recognition_level, languages, uses_language_correction,
            status, total_pages, pages_with_text, total_lines, duration_ms,
            peak_rss_bytes, created_at, started_at, completed_at
        ) VALUES (
            'run_test_001', ?, ?, 'AppleVision', '3.0',
            'Darwin', 200, 'accurate', 'en', 1,
            'in_progress', 1, 1, 1, 100.0,
            1000000, '2026-11-04T00:00:00Z', '2026-11-04T00:00:00Z', '2026-11-04T00:00:01Z'
        );
        """,
        (doc_id, sha256)
    )
    conn.commit()

    # Out-of-bounds coordinates should raise IntegrityError
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """
            INSERT INTO material_ocr_regions (
                id, ocr_run_id, page_number, region_index, primary_type,
                box_x, box_y, box_width, box_height, created_at
            ) VALUES (
                'reg_bad', 'run_test_001', 1, 1, 'printed_text',
                0.8, 0.8, 0.5, 0.5, '2026-11-04T00:00:00Z'
            );
            """
        )

# ============================================================================
# 2. Academic Content Classifier Unit Tests
# ============================================================================

def test_classifier_spatial_clustering():
    """Verifies that lines belonging to the same block are clustered into coherent regions."""
    lines = [
        {"lineNumber": 1, "text": "public class Test {", "boundingBox": [0.1, 0.8, 0.4, 0.02]},
        {"lineNumber": 2, "text": "    int x = 10;", "boundingBox": [0.12, 0.77, 0.3, 0.02]},
        {"lineNumber": 3, "text": "}", "boundingBox": [0.1, 0.74, 0.05, 0.02]},
        # Separated far below: Prose explanation
        {"lineNumber": 4, "text": "This is a detailed explanation of variables.", "boundingBox": [0.1, 0.4, 0.7, 0.02]},
        {"lineNumber": 5, "text": "It explains memory allocation.", "boundingBox": [0.1, 0.37, 0.6, 0.02]}
    ]

    regions = AcademicContentClassifier.process_page_lines(lines)
    assert len(regions) == 2
    assert regions[0]["primary_type"] == "code"
    assert regions[1]["primary_type"] == "printed_text"
    assert regions[0]["line_count"] == 3
    assert regions[1]["line_count"] == 2

def test_classifier_multi_column_layout_separation():
    """Verifies that multi-column academic pages maintain column separation across gutters."""
    lines = [
        # Left column (x in [0.08, 0.45])
        {"lineNumber": 1, "text": "Left column introduction to greedy algorithms.", "boundingBox": [0.08, 0.8, 0.35, 0.02]},
        {"lineNumber": 2, "text": "It builds a solution piece by piece.", "boundingBox": [0.08, 0.76, 0.33, 0.02]},
        {"lineNumber": 3, "text": "Always choosing the next optimal piece.", "boundingBox": [0.08, 0.72, 0.34, 0.02]},
        # Right column (x in [0.55, 0.92], separated by 0.10 gutter)
        {"lineNumber": 4, "text": "Right column discussion on dynamic programming.", "boundingBox": [0.55, 0.8, 0.35, 0.02]},
        {"lineNumber": 5, "text": "It solves overlapping subproblems efficiently.", "boundingBox": [0.55, 0.76, 0.34, 0.02]},
        {"lineNumber": 6, "text": "Storing intermediate results in a table.", "boundingBox": [0.55, 0.72, 0.33, 0.02]}
    ]
    regions = AcademicContentClassifier.process_page_lines(lines)
    # Must form 2 separate column regions, NOT merge across the gutter
    assert len(regions) == 2
    assert all(r["primary_type"] == "printed_text" for r in regions)
    assert regions[0]["line_count"] == 3
    assert regions[1]["line_count"] == 3

def test_classifier_explicit_unknown_for_ambiguous_tokens():
    """Verifies that isolated or ambiguous tokens (e.g. <1>, >>, lone numbers) return 'unknown'."""
    lines = [
        {"lineNumber": 1, "text": "<1>", "boundingBox": [0.04, 0.90, 0.06, 0.03]}
    ]
    regions = AcademicContentClassifier.process_page_lines(lines)
    assert len(regions) == 1
    assert regions[0]["primary_type"] == "unknown"
    assert regions[0]["raw_text"] == "<1>"

def test_classifier_handwritten_code_multi_tagging():
    """Verifies that handwritten code receives primary 'code' and secondary 'handwritten_text'."""
    lines = [
        {"lineNumber": 1, "text": "statie int magoty element (intl] arr) I", "boundingBox": [0.25, 0.89, 0.6, 0.08]},
        {"lineNumber": 2, "text": "int candidate =0;", "boundingBox": [0.30, 0.85, 0.25, 0.04]},
        {"lineNumber": 3, "text": "fox (int num o avr) é", "boundingBox": [0.30, 0.74, 0.3, 0.05]},
        {"lineNumber": 4, "text": "if (count ==0) candidate = num;", "boundingBox": [0.37, 0.68, 0.4, 0.05]},
        {"lineNumber": 5, "text": "cont ++;", "boundingBox": [0.50, 0.56, 0.15, 0.04]},
        {"lineNumber": 6, "text": "retum candidate;", "boundingBox": [0.45, 0.50, 0.3, 0.05]}
    ]
    regions = AcademicContentClassifier.process_page_lines(lines)
    assert len(regions) == 1
    assert regions[0]["primary_type"] == "code"
    assert "handwritten_text" in regions[0]["secondary_types"]

def test_classifier_blank_page_non_text_graphic():
    """Verifies that empty pages return 'non_text_graphic'."""
    regions = AcademicContentClassifier.process_page_lines([])
    assert len(regions) == 1
    assert regions[0]["primary_type"] == "non_text_graphic"

# ============================================================================
# 3. Specialized Content Handlers Tests
# ============================================================================

def test_code_handler_suggestions_and_indentation():
    """Verifies that CodeRecognitionHandler generates syntax repair hints without mutating source."""
    raw = "fox (int num : avr) {\ncont ++;\nretum count;\n}"
    analysis = CodeRecognitionHandler.analyze_code_region(raw, [])
    assert analysis["detected_language"] == "java"
    assert len(analysis["suggestions"]) >= 2
    # Verify unapplied
    assert analysis["suggestions"][0]["requires_confirmation"] is True
    assert "for" in analysis["suggestions"][0]["target_replacement"]

def test_math_handler_polynomial_and_asymptotic_detection():
    """Verifies that MathRecognitionHandler detects formulas and generates LaTeX representations."""
    raw = "An algorithm performs 5N3 + 1000N2 operations with O(N3) complexity."
    analysis = MathRecognitionHandler.analyze_math_region(raw)
    assert analysis["has_asymptotic_notation"] is True
    assert "O(N3)" in analysis["detected_asymptotic_bounds"]
    assert analysis["formatted_representation"] is not None
    assert "5N^3" in analysis["formatted_representation"]
    assert "1000N^2" in analysis["formatted_representation"]

def test_handwriting_handler_uncertainty_warning():
    """Verifies that HandwritingHandler flags uncertainty and issues student review warning."""
    region_data = {
        "confidence_signals": {"handwriting_score": 0.8, "mean_line_height": 0.05}
    }
    analysis = HandwritingHandler.analyze_handwriting_region(region_data)
    assert analysis["verification_required"] is True
    assert analysis["uncertainty_score"] >= 0.70
    assert "Handwritten content" in analysis["warning"]

# ============================================================================
# 4. Page Image Service & Native Rendering Tests
# ============================================================================

def test_page_image_service_render_and_crop(disposable_db):
    """Verifies on-demand page rendering and region cropping using native binary."""
    if not TC2_PATH.exists():
        pytest.skip("TC_2.pdf not available for native rendering test")

    doc_id, _ = seed_document(disposable_db, file_path=TC2_PATH)
    svc = PageImageService(database=disposable_db)

    # 1. Render Page 16
    page_img = svc.render_page(doc_id, page_number=16, dpi=100)
    assert page_img.exists()
    assert page_img.stat().st_size > 0

    # 2. Crop Region on Page 16
    crop_img = svc.crop_region(doc_id, page_number=16, box=(0.47, 0.22, 0.18, 0.06), dpi=100)
    assert crop_img.exists()
    assert crop_img.stat().st_size > 0
    assert crop_img.stat().st_size < page_img.stat().st_size

# ============================================================================
# 5. OCR Review & Correction Service Tests
# ============================================================================

def test_review_service_corrections_and_immutability(disposable_db):
    """Verifies that student corrections are recorded separately without mutating raw OCR lines."""
    doc_id, sha256 = seed_document(disposable_db)
    ocr_persist = OCRPersistenceService(database=disposable_db)

    # Build synthetic result with 1 page and 2 lines
    lines = [
        OCRLineSchema(line_number=1, text="statie int test() {", confidence=0.9, bounding_box=[0.1, 0.8, 0.4, 0.05]),
        OCRLineSchema(line_number=2, text="retum 0;", confidence=0.8, bounding_box=[0.1, 0.7, 0.2, 0.05])
    ]
    pages = [
        OCRPageResultSchema(
            page_number=1, width=600.0, height=800.0, status="completed",
            raw_text="statie int test() {\nretum 0;", line_count=2, lines=lines,
            render_time_ms=5.0, recognize_time_ms=20.0, total_page_time_ms=25.0, mean_confidence=0.85
        )
    ]
    doc_result = OCRDocumentResultSchema(
        engine="AppleVision", engine_version="3.0", os_version="Darwin",
        dpi=200, uses_language_correction=True, recognition_level="accurate",
        total_pages=1, pages_with_text=1, total_lines=2, total_duration_ms=25.0,
        peak_rss_bytes=1000000, page_level_failures=[], pages=pages
    )

    run_id = ocr_persist.save_ocr_run(document_id=doc_id, ocr_result=doc_result, recorded_sha256=sha256)

    review_svc = OCRReviewService(database=disposable_db)
    summary = review_svc.get_document_review_summary(doc_id)
    assert summary["has_ocr_run"] is True
    assert summary["review_progress"]["total_regions"] >= 1

    page_detail = review_svc.get_page_review_detail(doc_id, 1)
    region = page_detail["regions"][0]
    region_id = region["id"]

    # Record correction: student edits "statie int test() {\nretum 0;" -> "static int test() {\nreturn 0;"
    corrected_text = "static int test() {\nreturn 0;"
    review_svc.record_correction(
        document_id=doc_id,
        region_id=region_id,
        action="edit",
        corrected_text=corrected_text
    )

    # Verify effective text vs raw text
    updated_page = review_svc.get_page_review_detail(doc_id, 1)
    updated_reg = updated_page["regions"][0]
    assert updated_reg["effective_text"] == corrected_text
    assert updated_reg["raw_text"] == "statie int test() {\nretum 0;"  # Raw OCR preserved!
    assert updated_reg["review_status"] == "edited"

    # Verify effective document text assembly
    eff_text = review_svc.get_effective_document_text(doc_id)
    assert "static int test()" in eff_text
    assert "return 0;" in eff_text

# ============================================================================
# 6. End-to-End Pipeline Integration Test
# ============================================================================

def test_full_material_pipeline_e2e(client: TestClient, temp_db: Database):
    """
    Verifies the complete 12-step flow:
    Upload -> OCR -> Region Classification -> Student Review/Correction -> Grounded Syllabus Extraction -> Topic Approval.
    """
    if not TC2_PATH.exists():
        pytest.skip("TC_2.pdf not available for E2E test")

    # Step 1: Upload document
    with open(TC2_PATH, "rb") as f:
        resp = client.post(
            "/api/v1/materials/upload",
            data={"subject_id": "ips"},
            files={"file": ("TC_2.pdf", f, "application/pdf")}
        )
    assert resp.status_code in [200, 201]
    doc_id = resp.json()["id"]

    # Step 4-7: Trigger Native OCR and Region Classification
    ocr_resp = client.post(f"/api/v1/materials/{doc_id}/run-ocr?dpi=100")
    assert ocr_resp.status_code == 200
    ocr_data = ocr_resp.json()
    assert ocr_data["total_pages"] == 22
    assert ocr_data["total_lines"] > 0

    # Step 8: Inspect review workspace
    rev_resp = client.get(f"/api/v1/materials/{doc_id}/review")
    assert rev_resp.status_code == 200
    rev_data = rev_resp.json()
    assert rev_data["has_ocr_run"] is True
    assert rev_data["review_progress"]["total_regions"] > 0

    # Page 11 review (Handwritten Java Pseudocode)
    p11_resp = client.get(f"/api/v1/materials/{doc_id}/pages/11/review")
    assert p11_resp.status_code == 200
    p11_data = p11_resp.json()
    code_reg = next(r for r in p11_data["regions"] if r["effective_classification"] == "code")
    assert "handwritten_text" in code_reg["secondary_types"]

    # Student corrects the handwritten code function signature
    corr_resp = client.post(
        f"/api/v1/materials/{doc_id}/regions/{code_reg['id']}/correct",
        json={
            "action": "edit",
            "corrected_text": "static int majority_element(int[] arr) {\n    int count = 0;\n    return candidate;\n}"
        }
    )
    assert corr_resp.status_code == 200

    # Step 9: Extract Grounded Syllabus
    extract_resp = client.post(f"/api/v1/materials/{doc_id}/extract-topics")
    assert extract_resp.status_code == 200
    staged = extract_resp.json()
    assert staged["document_id"] == doc_id
    assert staged["total_topics_found"] > 0

    # Step 11: Student approves topics
    topics_to_approve = [
        {
            "temp_id": t["temp_id"],
            "title": t["title"],
            "unit_title": t.get("unit_title"),
            "chapter_title": t.get("chapter_title"),
            "description": "Approved from OCR",
            "learning_status": "not_started",
            "sort_order": idx + 1,
            "explicit_prerequisites": t.get("explicit_prerequisites", []),
            "subtopics": [
                {
                    "title": st["title"],
                    "raw_text": st.get("raw_text", ""),
                    "source_page": st.get("source_page"),
                    "source_chunk_id": st.get("source_chunk_id"),
                    "sort_order": s_idx + 1
                }
                for s_idx, st in enumerate(t.get("subtopics", []))
            ],
            "source_pages": t.get("source_pages", [1])
        }
        for idx, t in enumerate(staged["topics"][:3])  # Approve first 3 topics
    ]

    batch_resp = client.post(
        "/api/v1/topics/batch-approve",
        json={
            "document_id": doc_id,
            "subject_id": "ips",
            "topics": topics_to_approve,
            "rejected_temp_ids": []
        }
    )
    assert batch_resp.status_code == 200
    batch_data = batch_resp.json()
    assert batch_data["approved_topics_count"] == 3

    # Step 12: Verify topics exist in academic knowledge with canonical learning_status 'not_started'
    topics_resp = client.get("/api/v1/topics?subject_id=ips")
    assert topics_resp.status_code == 200
    persisted = topics_resp.json()
    assert len(persisted) >= 3
    for top in persisted:
        assert top["learning_status"] in ["not_started", "currently_learning", "learned", "mastered"]
