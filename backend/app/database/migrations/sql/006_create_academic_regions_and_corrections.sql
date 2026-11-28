-- Migration 006: Create academic content regions and student correction tables
-- PracticeGO Phase 3 Stage 3.5.5.2 & Stage 3.5.6

-- ============================================================================
-- 1. Academic Content Regions (material_ocr_regions)
-- ============================================================================
CREATE TABLE IF NOT EXISTS material_ocr_regions (
    id TEXT PRIMARY KEY,
    ocr_run_id TEXT NOT NULL REFERENCES material_ocr_runs(id) ON DELETE CASCADE,
    page_number INTEGER NOT NULL CHECK(page_number >= 1),
    region_index INTEGER NOT NULL CHECK(region_index >= 1),
    primary_type TEXT NOT NULL CHECK(
        primary_type IN (
            'printed_text',
            'handwritten_text',
            'code',
            'mathematical_notation',
            'diagram_or_graph',
            'non_text_graphic',
            'mixed',
            'unknown'
        )
    ),
    secondary_types_json TEXT NOT NULL DEFAULT '[]',
    box_x REAL NOT NULL CHECK(box_x >= 0.0 AND box_x <= 1.0),
    box_y REAL NOT NULL CHECK(box_y >= 0.0 AND box_y <= 1.0),
    box_width REAL NOT NULL CHECK(box_width >= 0.0 AND box_width <= 1.0),
    box_height REAL NOT NULL CHECK(box_height >= 0.0 AND box_height <= 1.0),
    confidence_signals_json TEXT NOT NULL DEFAULT '{}',
    raw_text TEXT NOT NULL DEFAULT '',
    line_count INTEGER NOT NULL DEFAULT 0 CHECK(line_count >= 0),
    review_status TEXT NOT NULL DEFAULT 'pending' CHECK(
        review_status IN ('pending', 'accepted', 'edited', 'unreadable', 'incorrect_classification')
    ),
    created_at TEXT NOT NULL,
    CHECK(box_x + box_width <= 1.0001),
    CHECK(box_y + box_height <= 1.0001),
    UNIQUE(ocr_run_id, page_number, region_index)
);

CREATE INDEX IF NOT EXISTS idx_ocr_regions_run_id ON material_ocr_regions(ocr_run_id);
CREATE INDEX IF NOT EXISTS idx_ocr_regions_run_page ON material_ocr_regions(ocr_run_id, page_number);
CREATE INDEX IF NOT EXISTS idx_ocr_regions_type ON material_ocr_regions(primary_type);
CREATE INDEX IF NOT EXISTS idx_ocr_regions_review_status ON material_ocr_regions(review_status);

-- ============================================================================
-- 2. Region-to-Line Links (material_ocr_region_lines)
-- ============================================================================
CREATE TABLE IF NOT EXISTS material_ocr_region_lines (
    region_id TEXT NOT NULL REFERENCES material_ocr_regions(id) ON DELETE CASCADE,
    line_id TEXT NOT NULL REFERENCES material_ocr_lines(id) ON DELETE CASCADE,
    PRIMARY KEY (region_id, line_id)
);

CREATE INDEX IF NOT EXISTS idx_region_lines_line_id ON material_ocr_region_lines(line_id);

-- ============================================================================
-- 3. Student Review & Correction History (material_ocr_corrections)
-- ============================================================================
CREATE TABLE IF NOT EXISTS material_ocr_corrections (
    id TEXT PRIMARY KEY,
    region_id TEXT NOT NULL REFERENCES material_ocr_regions(id) ON DELETE CASCADE,
    ocr_run_id TEXT NOT NULL REFERENCES material_ocr_runs(id) ON DELETE CASCADE,
    page_number INTEGER NOT NULL CHECK(page_number >= 1),
    action TEXT NOT NULL CHECK(
        action IN ('accept', 'edit', 'mark_unreadable', 'mark_incorrect_classification')
    ),
    original_text TEXT NOT NULL,
    corrected_text TEXT NOT NULL,
    original_classification TEXT NOT NULL,
    corrected_classification TEXT DEFAULT NULL,
    notes TEXT DEFAULT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ocr_corrections_region_id ON material_ocr_corrections(region_id);
CREATE INDEX IF NOT EXISTS idx_ocr_corrections_run_id ON material_ocr_corrections(ocr_run_id);
CREATE INDEX IF NOT EXISTS idx_ocr_corrections_action ON material_ocr_corrections(action);

-- ============================================================================
-- 4. Immutability & Audit Triggers
-- ============================================================================

-- Regions: raw OCR data, coordinates, and linkages are strictly immutable
CREATE TRIGGER IF NOT EXISTS trg_prevent_ocr_regions_insert_on_completed_run
BEFORE INSERT ON material_ocr_regions
FOR EACH ROW
WHEN (SELECT status FROM material_ocr_runs WHERE id = NEW.ocr_run_id) IN ('completed', 'partial', 'failed')
BEGIN
    SELECT RAISE(ABORT, 'Cannot insert OCR region: associated OCR run is already completed and immutable.');
END;

CREATE TRIGGER IF NOT EXISTS trg_prevent_ocr_regions_delete
BEFORE DELETE ON material_ocr_regions
BEGIN
    SELECT RAISE(ABORT, 'material_ocr_regions is strictly append-only: DELETE operations are forbidden.');
END;

CREATE TRIGGER IF NOT EXISTS trg_prevent_ocr_regions_raw_update
BEFORE UPDATE ON material_ocr_regions
FOR EACH ROW
WHEN OLD.raw_text != NEW.raw_text
  OR OLD.box_x != NEW.box_x
  OR OLD.box_y != NEW.box_y
  OR OLD.box_width != NEW.box_width
  OR OLD.box_height != NEW.box_height
  OR OLD.ocr_run_id != NEW.ocr_run_id
  OR OLD.page_number != NEW.page_number
  OR OLD.region_index != NEW.region_index
BEGIN
    SELECT RAISE(ABORT, 'material_ocr_regions raw recognition and geometric data is immutable; only review_status may be updated.');
END;

-- Corrections: Audit trail is strictly append-only (no update, no delete)
CREATE TRIGGER IF NOT EXISTS trg_prevent_ocr_corrections_update
BEFORE UPDATE ON material_ocr_corrections
BEGIN
    SELECT RAISE(ABORT, 'material_ocr_corrections is strictly append-only: UPDATE operations are forbidden.');
END;

CREATE TRIGGER IF NOT EXISTS trg_prevent_ocr_corrections_delete
BEFORE DELETE ON material_ocr_corrections
BEGIN
    SELECT RAISE(ABORT, 'material_ocr_corrections is strictly append-only: DELETE operations are forbidden.');
END;
