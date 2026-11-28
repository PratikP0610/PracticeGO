-- Migration 004: Add four-level hierarchy and provenance support
-- PracticeGO Phase 3 Stage 3.3 Correction

-- 1. Topics Table Extension: container titles
ALTER TABLE topics ADD COLUMN unit_title TEXT DEFAULT NULL;
ALTER TABLE topics ADD COLUMN chapter_title TEXT DEFAULT NULL;

CREATE INDEX IF NOT EXISTS idx_topics_unit_title ON topics(subject_id, unit_title);
CREATE INDEX IF NOT EXISTS idx_topics_chapter_title ON topics(subject_id, chapter_title);

-- 2. Document Topic Links Extension: container provenance persistence
ALTER TABLE document_topic_links ADD COLUMN source_pages TEXT DEFAULT NULL;
ALTER TABLE document_topic_links ADD COLUMN source_chunk_ids TEXT DEFAULT NULL;
ALTER TABLE document_topic_links ADD COLUMN source_snippet TEXT DEFAULT NULL;

ALTER TABLE document_topic_links ADD COLUMN unit_source_page INTEGER DEFAULT NULL;
ALTER TABLE document_topic_links ADD COLUMN unit_source_chunk_id TEXT DEFAULT NULL;
ALTER TABLE document_topic_links ADD COLUMN unit_source_snippet TEXT DEFAULT NULL;

ALTER TABLE document_topic_links ADD COLUMN chapter_source_page INTEGER DEFAULT NULL;
ALTER TABLE document_topic_links ADD COLUMN chapter_source_chunk_id TEXT DEFAULT NULL;
ALTER TABLE document_topic_links ADD COLUMN chapter_source_snippet TEXT DEFAULT NULL;

CREATE INDEX IF NOT EXISTS idx_dlinks_unit_source ON document_topic_links(unit_source_chunk_id);
CREATE INDEX IF NOT EXISTS idx_dlinks_chapter_source ON document_topic_links(chapter_source_chunk_id);

-- 3. Document Subtopic Links Table: subtopic provenance persistence
CREATE TABLE IF NOT EXISTS document_subtopic_links (
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE RESTRICT,
    subtopic_id TEXT NOT NULL REFERENCES subtopics(id) ON DELETE RESTRICT,
    source_page INTEGER,
    source_chunk_id TEXT REFERENCES document_chunks(id) ON DELETE SET NULL,
    raw_text TEXT,
    relevance_score REAL DEFAULT 1.0,
    created_at TEXT NOT NULL,
    PRIMARY KEY (document_id, subtopic_id)
);
CREATE INDEX IF NOT EXISTS idx_dsublinks_chunk ON document_subtopic_links(source_chunk_id);
CREATE INDEX IF NOT EXISTS idx_dsublinks_subtopic ON document_subtopic_links(subtopic_id);

