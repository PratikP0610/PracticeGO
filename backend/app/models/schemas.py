from typing import Any, Literal
from pydantic import BaseModel, Field

# ============================================================================
# Health & Status
# ============================================================================
class HealthResponse(BaseModel):
    status: str
    app_name: str
    version: str
    database_connected: bool
    database_integrity: str
    active_term: str | None
    free_tier_enforced: bool

# ============================================================================
# Academic Organization
# ============================================================================
class TermBase(BaseModel):
    name: str
    start_date: str | None = None
    end_date: str | None = None
    is_active: bool = False

class TermCreate(TermBase):
    id: str

class TermResponse(TermBase):
    id: str
    created_at: str

class SubjectBase(BaseModel):
    term_id: str
    name: str
    subtitle: str
    accent_color: str
    icon_name: str = "Code"
    is_coding: bool = True
    sort_order: int = 0

class SubjectCreate(SubjectBase):
    id: str

class SubjectResponse(SubjectBase):
    id: str
    created_at: str
    total_questions: int = 0
    completed_questions: int = 0
    progress_percent: float = 0.0
    accuracy_percent: float = 0.0

class SubtopicResponse(BaseModel):
    id: str
    topic_id: str
    title: str
    learning_status: str
    sort_order: int
    source_page: int | None = None
    source_chunk_id: str | None = None
    raw_text: str | None = None

class TopicBase(BaseModel):
    subject_id: str
    title: str
    unit_title: str | None = None
    chapter_title: str | None = None
    description: str | None = None
    learning_status: Literal["not_started", "currently_learning", "learned", "mastered"] = "not_started"
    sort_order: int = 0

class TopicCreate(TopicBase):
    id: str

class TopicResponse(TopicBase):
    id: str
    created_at: str
    subtopics: list[SubtopicResponse] = Field(default_factory=list)
    prerequisites: list[str] = Field(default_factory=list)
    completed_questions: int = 0
    total_questions: int = 0

# ============================================================================
# Questions & Question Banks
# ============================================================================
class QuestionBankBase(BaseModel):
    subject_id: str
    topic_id: str | None = None
    title: str
    difficulty: Literal["beginner", "intermediate", "advanced"]
    provenance: Literal["classic", "ai_generated", "past_exam", "manual"] = "classic"

class QuestionBankCreate(QuestionBankBase):
    id: str

class QuestionBankResponse(QuestionBankBase):
    id: str
    question_count: int = 0
    completion_percent: float = 0.0
    created_at: str

class TestCaseBase(BaseModel):
    __test__ = False
    input: str
    expected_output: str
    is_hidden: bool = False
    sort_order: int = 0

class TestCaseResponse(TestCaseBase):
    __test__ = False
    id: str
    question_id: str

class QuestionBase(BaseModel):
    subject_id: str
    question_bank_id: str | None = None
    topic_id: str | None = None
    subtopic_id: str | None = None
    title: str
    problem_statement: str
    type: Literal["coding", "mcq", "tracing", "debugging", "conceptual"]
    difficulty: Literal["beginner", "intermediate", "advanced"]
    starter_code: str | None = None
    reference_solution: str | None = None
    time_complexity: str | None = None
    space_complexity: str | None = None
    hints: list[str] = Field(default_factory=list)
    explanation: str | None = None
    correct_option_id: str | None = None
    mcq_options: list[dict[str, str]] = Field(default_factory=list)
    examples: list[dict[str, Any]] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)
    provenance: Literal["classic", "ai_generated", "past_exam", "manual"] = "classic"
    provenance_note: str | None = None
    verification_status: Literal["verified", "pending_review", "flagged"] = "verified"

class QuestionCreate(QuestionBase):
    id: str
    test_cases: list[TestCaseBase] = Field(default_factory=list)

class QuestionResponse(QuestionBase):
    id: str
    created_at: str
    test_cases: list[TestCaseResponse] = Field(default_factory=list)

# ============================================================================
# Attempts (Append-Only)
# ============================================================================
class AttemptCreate(BaseModel):
    question_id: str
    subject_id: str
    attempt_type: Literal["coding", "mcq"]
    submitted_code: str | None = None
    selected_option_id: str | None = None
    is_correct: bool
    score_percent: float = 0.0
    passed_test_cases: int = 0
    total_test_cases: int = 0
    test_results: list[dict[str, Any]] = Field(default_factory=list)
    runtime_ms: float | None = None
    memory_mb: float | None = None
    error_message: str | None = None

class AttemptResponse(AttemptCreate):
    id: str
    attempted_at: str

# ============================================================================
# Academic Tracking & Sessions (Phase 7 Enhanced)
# ============================================================================
class StudySessionBase(BaseModel):
    subject_id: str | None = None
    topic_id: str | None = None
    subtopic_id: str | None = None
    duration_seconds: int = 0
    active_duration_seconds: int = 0
    paused_duration_seconds: int = 0
    questions_attempted: int = 0
    questions_passed: int = 0
    questions_failed: int = 0
    coding_submissions_count: int = 0
    status: Literal["active", "paused", "completed", "abandoned"] = "completed"
    notes: str | None = None
    reflection: str | None = None

class StudySessionCreate(StudySessionBase):
    pass

class StudySessionResponse(StudySessionBase):
    id: str
    started_at: str
    ended_at: str | None = None

class StudySessionStartRequest(BaseModel):
    subject_id: str | None = None
    topic_id: str | None = None
    subtopic_id: str | None = None
    notes: str | None = None

class StudySessionPauseRequest(BaseModel):
    active_duration_seconds: int = Field(..., ge=0)

class StudySessionResumeRequest(BaseModel):
    paused_duration_seconds: int = Field(..., ge=0)

class StudySessionCompleteRequest(BaseModel):
    active_duration_seconds: int = Field(..., ge=0)
    paused_duration_seconds: int = Field(0, ge=0)
    questions_attempted: int = Field(0, ge=0)
    questions_passed: int = Field(0, ge=0)
    questions_failed: int = Field(0, ge=0)
    coding_submissions_count: int = Field(0, ge=0)
    reflection: str | None = None
    notes: str | None = None

class DailyTargetConfigRequest(BaseModel):
    target_date: str | None = None
    target_count: int = Field(20, ge=1, le=100)
    target_duration_minutes: int = Field(60, ge=5, le=480)
    focus_subjects: list[str] = Field(default_factory=lambda: ["ips", "maths", "webdev"])
    notes: str | None = None

class RoutineTaskCreateRequest(BaseModel):
    title: str
    target_date: str | None = None
    subject_id: str | None = None
    topic_id: str | None = None
    activity_type: str = "practice"
    target_count: int = Field(1, ge=1)

class RoutineTaskUpdateRequest(BaseModel):
    is_completed: bool | None = None
    completed_count: int | None = Field(None, ge=0)

class DailyTargetTaskResponse(BaseModel):
    id: str
    title: str
    subject_id: str | None = None
    topic_id: str | None = None
    activity_type: str = "practice"
    target_count: int = 1
    completed_count: int = 0
    is_completed: bool
    sort_order: int

class DailyTargetResponse(BaseModel):
    id: str
    target_date: str
    target_count: int
    completed_count: int
    target_duration_minutes: int = 60
    focus_subjects: list[str] = Field(default_factory=list)
    notes: str | None = None
    tasks: list[DailyTargetTaskResponse] = Field(default_factory=list)

class RevisionItemResponse(BaseModel):
    id: str
    question_id: str
    question_title: str
    subject_id: str
    topic_id: str | None = None
    topic_title: str | None = None
    priority: int = 1
    reason: Literal["failed_attempt", "manual_bookmark", "spaced_repetition"]
    explanation: str | None = None
    interval_days: int = 1
    review_count: int = 0
    added_at: str
    scheduled_for: str | None = None
    postponed_until: str | None = None
    status: Literal["pending", "completed", "postponed", "dismissed"] = "pending"
    is_resolved: bool = False

class RevisionPostponeRequest(BaseModel):
    days: int = Field(1, ge=1, le=30)

class StudyRecommendationResponse(BaseModel):
    id: str
    subject_id: str
    topic_id: str
    topic_title: str
    subtopic_id: str | None = None
    subtopic_title: str | None = None
    activity_type: Literal["study_material", "revise_topic", "solve_java", "solve_js", "solve_maths_mcq", "reattempt_mistakes"]
    reason: str
    priority: Literal["high", "medium", "low"]
    suggested_duration_minutes: int = 30
    prerequisites_met: bool = True
    prerequisite_details: list[dict[str, Any]] = Field(default_factory=list)
    canonical_learning_status: str = "not_started"
    measured_accuracy_percent: float | None = None
    status: Literal["active", "accepted", "completed", "dismissed"] = "active"
    created_at: str

class TopicPerformanceMetric(BaseModel):
    topic_id: str
    topic_title: str
    subject_id: str
    canonical_learning_status: str
    total_attempts: int
    correct_attempts: int
    accuracy_percent: float | None
    performance_band: Literal["insufficient_data", "critical_review", "needs_practice", "proficient"]
    recommended_priority: Literal["high", "medium", "low", "none"]
    recent_errors_count: int = 0
    last_attempted_at: str | None = None

class SubjectDetailedAnalytics(BaseModel):
    subject_id: str
    subject_name: str
    total_questions_attempted: int
    total_submissions: int
    accepted_submissions: int
    incorrect_submissions: int
    accuracy_percent: float | None
    compilation_syntax_errors: int = 0
    runtime_errors: int = 0
    repeated_mistakes_count: int = 0
    unanswered_mcqs_count: int = 0
    difficulty_breakdown: dict[str, dict[str, Any]] = Field(default_factory=dict)
    topics_performance: list[TopicPerformanceMetric] = Field(default_factory=list)

class OverallAnalyticsResponse(BaseModel):
    total_active_study_seconds: int
    total_active_study_hours: float
    total_sessions_completed: int
    weekly_consistency: list[dict[str, Any]] = Field(default_factory=list)
    accuracy_trends: list[dict[str, Any]] = Field(default_factory=list)
    subjects: dict[str, SubjectDetailedAnalytics] = Field(default_factory=dict)
    topics_needing_attention: list[TopicPerformanceMetric] = Field(default_factory=list)
    insufficient_data_topics: list[TopicPerformanceMetric] = Field(default_factory=list)

class QuoteResponse(BaseModel):
    id: str
    text: str
    author: str
    tag: str | None = None

# ============================================================================
# Backups
# ============================================================================
class BackupResponse(BaseModel):
    id: str
    filename: str
    file_path: str
    file_size_bytes: int
    backup_type: str
    status: str
    created_at: str

class RestoreRequest(BaseModel):
    backup_id: str

class RestoreResponse(BaseModel):
    status: str
    restored_from: str
    target_path: str
    restored_at: str
    integrity_status: str

# ============================================================================
# Analytics & Dashboard Aggregates
# ============================================================================
class DashboardSummary(BaseModel):
    active_term: TermResponse | None
    subjects: list[SubjectResponse]
    daily_target: DailyTargetResponse
    recent_attempts: list[AttemptResponse]
    quote: QuoteResponse
    total_questions_solved: int
    overall_accuracy_percent: float
    total_study_time_hours: float
    free_tier_status: dict[str, Any]

# ============================================================================
# Materials & Ingestion (Phase 3)
# ============================================================================
class DocumentChunkResponse(BaseModel):
    id: str
    document_id: str
    chunk_index: int
    page_number: int | None = None
    content: str
    token_count: int | None = None
    created_at: str

class DocumentResponse(BaseModel):
    id: str
    subject_id: str
    filename: str
    mime_type: str
    file_size_bytes: int
    page_count: int
    ocr_engine_used: str | None = None
    created_at: str
    is_duplicate: bool = False
    status: str = "created"

class DocumentDetailResponse(DocumentResponse):
    extracted_text: str | None = None
    chunks: list[DocumentChunkResponse] = Field(default_factory=list)

class TextMaterialCreate(BaseModel):
    subject_id: str = Field(..., min_length=1, description="Subject ID to associate the material with")
    title: str = Field(..., min_length=1, max_length=255, description="Document title or notes topic name")
    text_content: str = Field(..., min_length=1, description="Raw text or markdown content of the syllabus/notes")

# ============================================================================
# Grounded Syllabus Parsing & Staging (Stage 3.3)
# ============================================================================
class StagedSubtopic(BaseModel):
    title: str
    raw_text: str
    source_page: int | None = None
    source_chunk_id: str | None = None
    sort_order: int = 0

class StagedTopic(BaseModel):
    temp_id: str
    title: str
    unit_title: str | None = None
    chapter_title: str | None = None
    description: str | None = None
    learning_status: str = "not_started"
    sort_order: int = 0
    explicit_prerequisites: list[str] = Field(default_factory=list)
    subtopics: list[StagedSubtopic] = Field(default_factory=list)
    source_pages: list[int] = Field(default_factory=list)
    source_chunk_ids: list[str] = Field(default_factory=list)
    source_snippet: str | None = None
    unit_source_page: int | None = None
    unit_source_chunk_id: str | None = None
    unit_source_snippet: str | None = None
    chapter_source_page: int | None = None
    chapter_source_chunk_id: str | None = None
    chapter_source_snippet: str | None = None
    confidence_score: float = 1.0
    # Duplicate detection & review metadata
    matched_topic_id: str | None = None
    matched_topic_title: str | None = None
    is_potential_duplicate: bool = False
    duplicate_reason: str | None = None
    has_existing_attempts: bool = False
    # Review & confidence metadata
    is_uncertain: bool = False
    flag_reason: str | None = None

class UnclassifiedContent(BaseModel):
    page_number: int | None = None
    chunk_id: str | None = None
    text_snippet: str
    reason: str

class StagedTopicsResponse(BaseModel):
    document_id: str
    subject_id: str
    document_filename: str
    total_topics_found: int
    total_subtopics_found: int
    has_extractable_structure: bool = True
    extraction_status: str = "success"
    diagnostic_message: str | None = None
    topics: list[StagedTopic] = Field(default_factory=list)
    document_prerequisites: list[str] = Field(default_factory=list)
    unclassified_content: list[UnclassifiedContent] = Field(default_factory=list)
    parsed_at: str

# ============================================================================
# Topic Approval & Atomic Persistence (Stage 3.4)
# ============================================================================
class ApprovedSubtopic(BaseModel):
    id: str | None = None
    title: str = Field(..., min_length=1)
    raw_text: str | None = None
    source_page: int | None = None
    source_chunk_id: str | None = None
    sort_order: int = 0

class ApprovedTopic(BaseModel):
    temp_id: str | None = None
    existing_topic_id: str | None = None
    title: str = Field(..., min_length=1)
    unit_title: str | None = None
    chapter_title: str | None = None
    description: str | None = None
    learning_status: str = "not_started"
    sort_order: int = 0
    explicit_prerequisites: list[str] = Field(default_factory=list)
    subtopics: list[ApprovedSubtopic] = Field(default_factory=list)
    source_pages: list[int] = Field(default_factory=list)
    source_chunk_ids: list[str] = Field(default_factory=list)
    source_snippet: str | None = None
    unit_source_page: int | None = None
    unit_source_chunk_id: str | None = None
    unit_source_snippet: str | None = None
    chapter_source_page: int | None = None
    chapter_source_chunk_id: str | None = None
    chapter_source_snippet: str | None = None
    confidence_score: float = 1.0
    is_uncertain: bool = False
    flag_reason: str | None = None

class BatchTopicApprovalRequest(BaseModel):
    document_id: str = Field(..., min_length=1)
    subject_id: str = Field(..., min_length=1)
    topics: list[ApprovedTopic] = Field(..., min_length=1, description="List of approved topics (at least 1 required)")
    rejected_temp_ids: list[str] = Field(default_factory=list)

class BatchTopicApprovalResponse(BaseModel):
    success: bool
    document_id: str
    subject_id: str
    approved_topics_count: int
    created_topics_count: int
    updated_topics_count: int
    created_subtopics_count: int
    reused_subtopics_count: int
    rejected_topics_count: int
    saved_topic_ids: list[str]
    potential_duplicate_warnings: list[str] = Field(default_factory=list)
    approved_at: str

class SubtopicProvenanceItem(BaseModel):
    subtopic_id: str
    subtopic_title: str
    document_id: str
    document_filename: str | None = None
    source_page: int | None = None
    source_chunk_id: str | None = None
    raw_text: str | None = None

class TopicProvenanceItem(BaseModel):
    document_id: str
    document_filename: str | None = None
    relevance_score: float = 1.0
    source_pages: list[int] = Field(default_factory=list)
    source_chunk_ids: list[str] = Field(default_factory=list)
    source_snippet: str | None = None
    unit_source_page: int | None = None
    unit_source_chunk_id: str | None = None
    unit_source_snippet: str | None = None
    chapter_source_page: int | None = None
    chapter_source_chunk_id: str | None = None
    chapter_source_snippet: str | None = None

class TopicProvenanceResponse(BaseModel):
    topic_id: str
    topic_title: str
    unit_title: str | None = None
    chapter_title: str | None = None
    documents: list[TopicProvenanceItem] = Field(default_factory=list)
    subtopics: list[SubtopicProvenanceItem] = Field(default_factory=list)

# ============================================================================
# PDF-Centric Academic Hierarchy (Phase 8 PDF-First Workflow)
# ============================================================================
class DocumentSubtopicItem(BaseModel):
    id: str
    topic_id: str
    title: str
    learning_status: str
    sort_order: int
    source_page: int | None = None

class DocumentTopicItem(BaseModel):
    id: str
    subject_id: str
    title: str
    unit_title: str | None = None
    chapter_title: str | None = None
    description: str | None = None
    learning_status: str
    sort_order: int
    relevance_score: float | None = None
    source_pages: list[int] = Field(default_factory=list)
    source_snippet: str | None = None
    subtopics: list[DocumentSubtopicItem] = Field(default_factory=list)

class DocumentChapterGroup(BaseModel):
    chapter_title: str
    topics: list[DocumentTopicItem] = Field(default_factory=list)

class DocumentUnitGroup(BaseModel):
    unit_title: str
    chapters: list[DocumentChapterGroup] = Field(default_factory=list)

class DocumentHierarchyResponse(BaseModel):
    document_id: str
    filename: str
    subject_id: str
    page_count: int
    created_at: str
    total_topics: int
    total_subtopics: int
    units: list[DocumentUnitGroup] = Field(default_factory=list)



