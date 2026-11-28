-- 001_initial_schema.sql
-- PracticeGO Academic Data Layer: Full Relational Schema

-- ============================================================================
-- 1. Migration tracking table
-- ============================================================================
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    applied_at TEXT NOT NULL,
    checksum TEXT
);

-- ============================================================================
-- 2. Academic Terms / Semesters
-- ============================================================================
CREATE TABLE IF NOT EXISTS terms (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    start_date TEXT,
    end_date TEXT,
    is_active INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

-- ============================================================================
-- 3. Subjects
-- ============================================================================
CREATE TABLE IF NOT EXISTS subjects (
    id TEXT PRIMARY KEY,
    term_id TEXT NOT NULL REFERENCES terms(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    subtitle TEXT NOT NULL,
    accent_color TEXT NOT NULL,
    icon_name TEXT NOT NULL DEFAULT 'Code',
    is_coding INTEGER NOT NULL DEFAULT 1,
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_subjects_term_id ON subjects(term_id);

-- ============================================================================
-- 4. Topics
-- ============================================================================
CREATE TABLE IF NOT EXISTS topics (
    id TEXT PRIMARY KEY,
    subject_id TEXT NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    description TEXT,
    learning_status TEXT NOT NULL DEFAULT 'not_started' CHECK(learning_status IN ('not_started', 'currently_learning', 'learned', 'mastered')),
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_topics_subject_id ON topics(subject_id);

-- ============================================================================
-- 5. Subtopics
-- ============================================================================
CREATE TABLE IF NOT EXISTS subtopics (
    id TEXT PRIMARY KEY,
    topic_id TEXT NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    learning_status TEXT NOT NULL DEFAULT 'not_started' CHECK(learning_status IN ('not_started', 'currently_learning', 'learned', 'mastered')),
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_subtopics_topic_id ON subtopics(topic_id);

-- ============================================================================
-- 6. Topic Prerequisites
-- ============================================================================
CREATE TABLE IF NOT EXISTS topic_prerequisites (
    topic_id TEXT NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
    prerequisite_topic_id TEXT NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
    PRIMARY KEY (topic_id, prerequisite_topic_id)
);

-- ============================================================================
-- 7. Documents (Original uploaded materials & lecture notes)
-- ============================================================================
CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,
    subject_id TEXT NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
    filename TEXT NOT NULL,
    file_path TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    file_size_bytes INTEGER NOT NULL,
    page_count INTEGER DEFAULT 1,
    ocr_engine_used TEXT,
    extracted_text TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_documents_subject_id ON documents(subject_id);

-- ============================================================================
-- 8. Document Chunks
-- ============================================================================
CREATE TABLE IF NOT EXISTS document_chunks (
    id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL,
    page_number INTEGER,
    content TEXT NOT NULL,
    token_count INTEGER,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chunks_document_id ON document_chunks(document_id);

-- ============================================================================
-- 9. Document Topic Links
-- ============================================================================
CREATE TABLE IF NOT EXISTS document_topic_links (
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    topic_id TEXT NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
    relevance_score REAL DEFAULT 1.0,
    PRIMARY KEY (document_id, topic_id)
);

-- ============================================================================
-- 10. Question Banks
-- ============================================================================
CREATE TABLE IF NOT EXISTS question_banks (
    id TEXT PRIMARY KEY,
    subject_id TEXT NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
    topic_id TEXT REFERENCES topics(id) ON DELETE SET NULL,
    title TEXT NOT NULL,
    difficulty TEXT NOT NULL CHECK(difficulty IN ('beginner', 'intermediate', 'advanced')),
    provenance TEXT NOT NULL DEFAULT 'classic' CHECK(provenance IN ('classic', 'ai_generated', 'past_exam', 'manual')),
    question_count INTEGER NOT NULL DEFAULT 0,
    completion_percent REAL NOT NULL DEFAULT 0.0,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_question_banks_subject ON question_banks(subject_id);

-- ============================================================================
-- 11. Questions
-- ============================================================================
CREATE TABLE IF NOT EXISTS questions (
    id TEXT PRIMARY KEY,
    question_bank_id TEXT REFERENCES question_banks(id) ON DELETE SET NULL,
    subject_id TEXT NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
    topic_id TEXT REFERENCES topics(id) ON DELETE SET NULL,
    subtopic_id TEXT REFERENCES subtopics(id) ON DELETE SET NULL,
    title TEXT NOT NULL,
    problem_statement TEXT NOT NULL,
    type TEXT NOT NULL CHECK(type IN ('coding', 'mcq', 'tracing', 'debugging', 'conceptual')),
    difficulty TEXT NOT NULL CHECK(difficulty IN ('beginner', 'intermediate', 'advanced')),
    starter_code TEXT,
    reference_solution TEXT,
    time_complexity TEXT,
    space_complexity TEXT,
    hints TEXT, -- JSON array of strings
    explanation TEXT,
    correct_option_id TEXT, -- e.g. 'A', 'B', 'C', 'D' for MCQ
    mcq_options TEXT, -- JSON array of [{id, text}]
    examples TEXT, -- JSON array of [{input, output, explanation}]
    constraints TEXT, -- JSON array of strings
    provenance TEXT NOT NULL DEFAULT 'classic' CHECK(provenance IN ('classic', 'ai_generated', 'past_exam', 'manual')),
    provenance_note TEXT,
    verification_status TEXT NOT NULL DEFAULT 'verified' CHECK(verification_status IN ('verified', 'pending_review', 'flagged')),
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_questions_subject ON questions(subject_id);
CREATE INDEX IF NOT EXISTS idx_questions_topic ON questions(topic_id);
CREATE INDEX IF NOT EXISTS idx_questions_bank ON questions(question_bank_id);

-- ============================================================================
-- 12. Test Cases
-- ============================================================================
CREATE TABLE IF NOT EXISTS test_cases (
    id TEXT PRIMARY KEY,
    question_id TEXT NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
    input TEXT NOT NULL,
    expected_output TEXT NOT NULL,
    is_hidden INTEGER NOT NULL DEFAULT 0,
    sort_order INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_test_cases_question ON test_cases(question_id);

-- ============================================================================
-- 13. Attempts (APPEND-ONLY — NEVER OVERWRITTEN)
-- ============================================================================
CREATE TABLE IF NOT EXISTS attempts (
    id TEXT PRIMARY KEY,
    question_id TEXT NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
    subject_id TEXT NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
    attempt_type TEXT NOT NULL CHECK(attempt_type IN ('coding', 'mcq')),
    submitted_code TEXT,
    selected_option_id TEXT,
    is_correct INTEGER NOT NULL,
    score_percent REAL NOT NULL DEFAULT 0.0,
    passed_test_cases INTEGER DEFAULT 0,
    total_test_cases INTEGER DEFAULT 0,
    test_results TEXT, -- JSON array of execution results
    runtime_ms REAL,
    memory_mb REAL,
    error_message TEXT,
    attempted_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_attempts_question ON attempts(question_id);
CREATE INDEX IF NOT EXISTS idx_attempts_subject ON attempts(subject_id);
CREATE INDEX IF NOT EXISTS idx_attempts_timestamp ON attempts(attempted_at);

-- ============================================================================
-- 14. Study Sessions
-- ============================================================================
CREATE TABLE IF NOT EXISTS study_sessions (
    id TEXT PRIMARY KEY,
    subject_id TEXT REFERENCES subjects(id) ON DELETE SET NULL,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    duration_seconds INTEGER DEFAULT 0,
    questions_attempted INTEGER DEFAULT 0,
    questions_passed INTEGER DEFAULT 0,
    notes TEXT
);
CREATE INDEX IF NOT EXISTS idx_study_sessions_subject ON study_sessions(subject_id);

-- ============================================================================
-- 15. Revision Queue
-- ============================================================================
CREATE TABLE IF NOT EXISTS revision_queue (
    id TEXT PRIMARY KEY,
    question_id TEXT NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
    subject_id TEXT NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
    priority INTEGER NOT NULL DEFAULT 1,
    reason TEXT NOT NULL CHECK(reason IN ('failed_attempt', 'manual_bookmark', 'spaced_repetition')),
    added_at TEXT NOT NULL,
    scheduled_for TEXT,
    is_resolved INTEGER NOT NULL DEFAULT 0,
    resolved_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_revision_queue_question ON revision_queue(question_id);
CREATE INDEX IF NOT EXISTS idx_revision_queue_status ON revision_queue(is_resolved);

-- ============================================================================
-- 16. Daily Targets & Tasks
-- ============================================================================
CREATE TABLE IF NOT EXISTS daily_targets (
    id TEXT PRIMARY KEY,
    target_date TEXT NOT NULL UNIQUE, -- YYYY-MM-DD
    target_count INTEGER NOT NULL DEFAULT 20,
    completed_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_daily_targets_date ON daily_targets(target_date);

CREATE TABLE IF NOT EXISTS daily_target_tasks (
    id TEXT PRIMARY KEY,
    daily_target_id TEXT NOT NULL REFERENCES daily_targets(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    is_completed INTEGER NOT NULL DEFAULT 0,
    sort_order INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_daily_tasks_target ON daily_target_tasks(daily_target_id);

-- ============================================================================
-- 17. Motivational Quotes Library & Display History
-- ============================================================================
CREATE TABLE IF NOT EXISTS quotes (
    id TEXT PRIMARY KEY,
    text TEXT NOT NULL,
    author TEXT NOT NULL,
    tag TEXT,
    is_active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS quote_history (
    id TEXT PRIMARY KEY,
    quote_id TEXT NOT NULL REFERENCES quotes(id) ON DELETE CASCADE,
    displayed_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_quote_history_displayed ON quote_history(displayed_at);

-- ============================================================================
-- 18. AI Management & API Usage Ledger (Strict ₹0 Free Tier Auditing)
-- ============================================================================
CREATE TABLE IF NOT EXISTS api_usage_ledger (
    id TEXT PRIMARY KEY,
    provider TEXT NOT NULL DEFAULT 'gemini',
    model_identifier TEXT NOT NULL,
    endpoint TEXT NOT NULL,
    request_timestamp TEXT NOT NULL,
    response_timestamp TEXT,
    latency_ms INTEGER,
    http_status INTEGER,
    prompt_tokens INTEGER DEFAULT 0,
    completion_tokens INTEGER DEFAULT 0,
    total_tokens INTEGER DEFAULT 0,
    is_quota_error INTEGER NOT NULL DEFAULT 0,
    error_message TEXT,
    generation_batch_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_api_ledger_timestamp ON api_usage_ledger(request_timestamp);
CREATE INDEX IF NOT EXISTS idx_api_ledger_model ON api_usage_ledger(model_identifier);

-- ============================================================================
-- 19. Application Settings (Key-Value)
-- ============================================================================
CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- ============================================================================
-- 20. Backup Records
-- ============================================================================
CREATE TABLE IF NOT EXISTS backup_records (
    id TEXT PRIMARY KEY,
    filename TEXT NOT NULL,
    file_path TEXT NOT NULL,
    file_size_bytes INTEGER NOT NULL,
    backup_type TEXT NOT NULL CHECK(backup_type IN ('automatic', 'manual', 'term_export')),
    status TEXT NOT NULL DEFAULT 'valid' CHECK(status IN ('valid', 'corrupted')),
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_backup_records_created ON backup_records(created_at);

