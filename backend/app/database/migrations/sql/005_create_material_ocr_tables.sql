-- Migration 005: Create material OCR run, page, and line tables with provenance and immutability triggers
-- PracticeGO Phase 3 Stage 3.5.4: OCR Storage & Provenance

-- ============================================================================
-- 1. OCR Processing Runs (material_ocr_runs)
-- ============================================================================
CREATE TABLE IF NOT EXISTS material_ocr_runs (
    id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE RESTRICT,
    source_document_sha256 TEXT NOT NULL,
    engine TEXT NOT NULL,
    engine_version TEXT NOT NULL,
    os_version TEXT NOT NULL,
    dpi INTEGER NOT NULL CHECK(dpi > 0),
    recognition_level TEXT NOT NULL,
    languages TEXT NOT NULL DEFAULT 'en',
    uses_language_correction INTEGER NOT NULL DEFAULT 1 CHECK(uses_language_correction IN (0, 1)),
    status TEXT NOT NULL CHECK(status IN ('in_progress', 'completed', 'partial', 'failed')),
    total_pages INTEGER NOT NULL CHECK(total_pages >= 1),
    pages_with_text INTEGER NOT NULL CHECK(pages_with_text >= 0),
    total_lines INTEGER NOT NULL CHECK(total_lines >= 0),
    duration_ms REAL NOT NULL CHECK(duration_ms >= 0.0),
    peak_rss_bytes INTEGER NOT NULL CHECK(peak_rss_bytes >= 0),
    created_at TEXT NOT NULL,
    started_at TEXT NOT NULL,
    completed_at TEXT NOT NULL,
    error_message TEXT DEFAULT NULL,
    CHECK(pages_with_text <= total_pages)
);

CREATE INDEX IF NOT EXISTS idx_ocr_runs_document_id ON material_ocr_runs(document_id);
CREATE INDEX IF NOT EXISTS idx_ocr_runs_created_at ON material_ocr_runs(created_at);
CREATE INDEX IF NOT EXISTS idx_ocr_runs_status ON material_ocr_runs(status);

-- ============================================================================
-- 2. OCR Pages (material_ocr_pages)
-- ============================================================================
CREATE TABLE IF NOT EXISTS material_ocr_pages (
    id TEXT PRIMARY KEY,
    ocr_run_id TEXT NOT NULL REFERENCES material_ocr_runs(id) ON DELETE CASCADE,
    page_number INTEGER NOT NULL CHECK(page_number >= 1),
    width REAL NOT NULL CHECK(width > 0.0),
    height REAL NOT NULL CHECK(height > 0.0),
    status TEXT NOT NULL CHECK(status IN ('completed', 'no_text', 'error')),
    raw_text TEXT NOT NULL DEFAULT '',
    line_count INTEGER NOT NULL DEFAULT 0 CHECK(line_count >= 0),
    render_time_ms REAL NOT NULL DEFAULT 0.0 CHECK(render_time_ms >= 0.0),
    recognize_time_ms REAL NOT NULL DEFAULT 0.0 CHECK(recognize_time_ms >= 0.0),
    error_message TEXT DEFAULT NULL,
    UNIQUE(ocr_run_id, page_number)
);

CREATE INDEX IF NOT EXISTS idx_ocr_pages_run_id ON material_ocr_pages(ocr_run_id);
CREATE INDEX IF NOT EXISTS idx_ocr_pages_run_page ON material_ocr_pages(ocr_run_id, page_number);

-- ============================================================================
-- 3. OCR Lines (material_ocr_lines)
-- ============================================================================
CREATE TABLE IF NOT EXISTS material_ocr_lines (
    id TEXT PRIMARY KEY,
    ocr_page_id TEXT NOT NULL REFERENCES material_ocr_pages(id) ON DELETE CASCADE,
    line_number INTEGER NOT NULL CHECK(line_number >= 1),
    text TEXT NOT NULL,
    confidence REAL NOT NULL CHECK(confidence >= 0.0 AND confidence <= 1.0),
    box_x REAL NOT NULL CHECK(box_x >= 0.0 AND box_x <= 1.0),
    box_y REAL NOT NULL CHECK(box_y >= 0.0 AND box_y <= 1.0),
    box_width REAL NOT NULL CHECK(box_width >= 0.0 AND box_width <= 1.0),
    box_height REAL NOT NULL CHECK(box_height >= 0.0 AND box_height <= 1.0),
    CHECK(box_x + box_width <= 1.0001),
    CHECK(box_y + box_height <= 1.0001),
    UNIQUE(ocr_page_id, line_number)
);

CREATE INDEX IF NOT EXISTS idx_ocr_lines_page_id ON material_ocr_lines(ocr_page_id);
CREATE INDEX IF NOT EXISTS idx_ocr_lines_page_line ON material_ocr_lines(ocr_page_id, line_number);

-- ============================================================================
-- 4. Append-Only Immutability Triggers (Enforcing Historical Integrity)
-- ============================================================================

CREATE TRIGGER IF NOT EXISTS trg_prevent_ocr_runs_update
BEFORE UPDATE ON material_ocr_runs
FOR EACH ROW
WHEN OLD.status IN ('completed', 'partial', 'failed')
BEGIN
    SELECT RAISE(ABORT, 'material_ocr_runs is strictly append-only: UPDATE operations are forbidden.');
END;

CREATE TRIGGER IF NOT EXISTS trg_prevent_ocr_runs_metadata_update
BEFORE UPDATE ON material_ocr_runs
FOR EACH ROW
WHEN OLD.document_id != NEW.document_id
  OR OLD.source_document_sha256 != NEW.source_document_sha256
  OR OLD.engine != NEW.engine
  OR OLD.engine_version != NEW.engine_version
  OR OLD.created_at != NEW.created_at
BEGIN
    SELECT RAISE(ABORT, 'material_ocr_runs core metadata is immutable.');
END;

CREATE TRIGGER IF NOT EXISTS trg_prevent_ocr_runs_delete
BEFORE DELETE ON material_ocr_runs
BEGIN
    SELECT RAISE(ABORT, 'material_ocr_runs is strictly append-only: DELETE operations are forbidden.');
END;

CREATE TRIGGER IF NOT EXISTS trg_prevent_ocr_pages_insert_on_completed_run
BEFORE INSERT ON material_ocr_pages
FOR EACH ROW
WHEN (SELECT status FROM material_ocr_runs WHERE id = NEW.ocr_run_id) IN ('completed', 'partial', 'failed')
BEGIN
    SELECT RAISE(ABORT, 'Cannot insert OCR page: associated OCR run is already completed and immutable.');
END;

CREATE TRIGGER IF NOT EXISTS trg_prevent_ocr_pages_update
BEFORE UPDATE ON material_ocr_pages
BEGIN
    SELECT RAISE(ABORT, 'material_ocr_pages is strictly append-only: UPDATE operations are forbidden.');
END;

CREATE TRIGGER IF NOT EXISTS trg_prevent_ocr_pages_delete
BEFORE DELETE ON material_ocr_pages
BEGIN
    SELECT RAISE(ABORT, 'material_ocr_pages is strictly append-only: DELETE operations are forbidden.');
END;

CREATE TRIGGER IF NOT EXISTS trg_prevent_ocr_lines_insert_on_completed_run
BEFORE INSERT ON material_ocr_lines
FOR EACH ROW
WHEN (
    SELECT r.status
    FROM material_ocr_pages p
    JOIN material_ocr_runs r ON p.ocr_run_id = r.id
    WHERE p.id = NEW.ocr_page_id
) IN ('completed', 'partial', 'failed')
BEGIN
    SELECT RAISE(ABORT, 'Cannot insert OCR line: associated OCR run is already completed and immutable.');
END;

CREATE TRIGGER IF NOT EXISTS trg_prevent_ocr_lines_update
BEFORE UPDATE ON material_ocr_lines
BEGIN
    SELECT RAISE(ABORT, 'material_ocr_lines is strictly append-only: UPDATE operations are forbidden.');
END;

CREATE TRIGGER IF NOT EXISTS trg_prevent_ocr_lines_delete
BEFORE DELETE ON material_ocr_lines
BEGIN
    SELECT RAISE(ABORT, 'material_ocr_lines is strictly append-only: DELETE operations are forbidden.');
END;
