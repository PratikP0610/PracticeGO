-- 007_learning_analytics_and_study_planner.sql
-- Migration 007: Learning Analytics, Study Session Tracker & Personalised Study Planner (Phase 7)
--
-- REASON FOR MIGRATION:
-- Phase 7 requires persistent multi-subject study session tracking (active vs paused duration,
-- session lifecycle state, topic/subtopic attribution, reflection notes), configurable daily
-- practice routines (preferred duration, subject focus, task targets), explainable revision
-- interval scheduling (spaced intervals, postponement, dismissal), and personalized study recommendations.
--
-- BACKWARD COMPATIBILITY:
-- Retains all baseline tables from Migration 001-004. Columns added via ALTER TABLE carry safe defaults
-- ensuring full forward and backward compatibility.

-- 1. Enhance Study Sessions with lifecycle, active/paused durations, and academic attribution
ALTER TABLE study_sessions ADD COLUMN topic_id TEXT REFERENCES topics(id) ON DELETE SET NULL;
ALTER TABLE study_sessions ADD COLUMN subtopic_id TEXT REFERENCES subtopics(id) ON DELETE SET NULL;
ALTER TABLE study_sessions ADD COLUMN active_duration_seconds INTEGER NOT NULL DEFAULT 0;
ALTER TABLE study_sessions ADD COLUMN paused_duration_seconds INTEGER NOT NULL DEFAULT 0;
ALTER TABLE study_sessions ADD COLUMN questions_failed INTEGER NOT NULL DEFAULT 0;
ALTER TABLE study_sessions ADD COLUMN coding_submissions_count INTEGER NOT NULL DEFAULT 0;
ALTER TABLE study_sessions ADD COLUMN status TEXT NOT NULL DEFAULT 'completed' CHECK(status IN ('active', 'paused', 'completed', 'abandoned'));
ALTER TABLE study_sessions ADD COLUMN reflection TEXT;

CREATE INDEX IF NOT EXISTS idx_study_sessions_topic ON study_sessions(topic_id);
CREATE INDEX IF NOT EXISTS idx_study_sessions_status ON study_sessions(status);
CREATE INDEX IF NOT EXISTS idx_study_sessions_started_at ON study_sessions(started_at);

-- 2. Enhance Daily Targets with configurable duration and subject focus
ALTER TABLE daily_targets ADD COLUMN target_duration_minutes INTEGER NOT NULL DEFAULT 60;
ALTER TABLE daily_targets ADD COLUMN focus_subjects TEXT; -- JSON array of subject IDs e.g. ["ips", "maths"]
ALTER TABLE daily_targets ADD COLUMN notes TEXT;

-- 3. Enhance Daily Target Tasks with subject/topic linkage and activity typing
ALTER TABLE daily_target_tasks ADD COLUMN subject_id TEXT REFERENCES subjects(id) ON DELETE SET NULL;
ALTER TABLE daily_target_tasks ADD COLUMN topic_id TEXT REFERENCES topics(id) ON DELETE SET NULL;
ALTER TABLE daily_target_tasks ADD COLUMN activity_type TEXT NOT NULL DEFAULT 'practice' CHECK(activity_type IN ('study_material', 'revise_topic', 'solve_java', 'solve_js', 'solve_maths_mcq', 'reattempt_mistakes', 'practice'));
ALTER TABLE daily_target_tasks ADD COLUMN target_count INTEGER NOT NULL DEFAULT 1;
ALTER TABLE daily_target_tasks ADD COLUMN completed_count INTEGER NOT NULL DEFAULT 0;

-- 4. Enhance Revision Queue with explainable interval scheduling and postponement
ALTER TABLE revision_queue ADD COLUMN interval_days INTEGER NOT NULL DEFAULT 1;
ALTER TABLE revision_queue ADD COLUMN review_count INTEGER NOT NULL DEFAULT 0;
ALTER TABLE revision_queue ADD COLUMN postponed_until TEXT;
ALTER TABLE revision_queue ADD COLUMN status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'completed', 'postponed', 'dismissed'));
ALTER TABLE revision_queue ADD COLUMN explanation TEXT;

CREATE INDEX IF NOT EXISTS idx_revision_queue_scheduled ON revision_queue(scheduled_for);
CREATE INDEX IF NOT EXISTS idx_revision_queue_postponed ON revision_queue(postponed_until);

-- 5. Personalised Study Recommendations Table
CREATE TABLE IF NOT EXISTS study_recommendations (
    id TEXT PRIMARY KEY,
    subject_id TEXT NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
    topic_id TEXT NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
    subtopic_id TEXT REFERENCES subtopics(id) ON DELETE SET NULL,
    activity_type TEXT NOT NULL CHECK(activity_type IN ('study_material', 'revise_topic', 'solve_java', 'solve_js', 'solve_maths_mcq', 'reattempt_mistakes')),
    reason TEXT NOT NULL,
    priority TEXT NOT NULL CHECK(priority IN ('high', 'medium', 'low')),
    suggested_duration_minutes INTEGER NOT NULL DEFAULT 30,
    prerequisites_met INTEGER NOT NULL DEFAULT 1,
    prerequisite_details TEXT, -- JSON array of prerequisite checks
    status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active', 'accepted', 'completed', 'dismissed')),
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_study_rec_subject ON study_recommendations(subject_id);
CREATE INDEX IF NOT EXISTS idx_study_rec_topic ON study_recommendations(topic_id);
CREATE INDEX IF NOT EXISTS idx_study_rec_status ON study_recommendations(status);

