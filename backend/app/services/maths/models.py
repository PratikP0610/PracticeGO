"""
Pydantic Schemas for Phase 6 Mathematics MCQ Engine.
"""

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field


class MathsMCQOption(BaseModel):
    id: str = Field(..., description="Option identifier, e.g., 'A', 'B', 'C', 'D'")
    text: str = Field(..., description="Mathematical option content")
    distractor_reason: Optional[str] = Field(None, description="Diagnostic explanation if this option is a distractor")


class MathsPracticeQuestion(BaseModel):
    id: str
    subject_id: str = "maths"
    topic_id: Optional[str] = None
    subtopic_id: Optional[str] = None
    topic_title: Optional[str] = None
    subtopic_title: Optional[str] = None
    title: str
    problem_statement: str
    difficulty: Literal["beginner", "intermediate", "advanced"]
    type: Literal["mcq"] = "mcq"
    options: List[MathsMCQOption]
    hints: List[str] = Field(default_factory=list)
    provenance: Literal["classic", "ai_generated", "past_exam", "manual"] = "classic"
    provenance_note: Optional[str] = None
    verification_status: Literal["verified", "pending_review", "flagged"] = "verified"
    created_at: str


class MathsEvaluateRequest(BaseModel):
    question_id: str
    selected_option_id: Optional[str] = Field(None, description="'A', 'B', 'C', 'D' or None if unanswered")
    time_taken_ms: Optional[float] = Field(None, description="Time taken to answer in milliseconds")
    persist_attempt: bool = Field(True, description="Whether to persist this evaluation to the attempts table")


class DistractorInfo(BaseModel):
    option_id: str
    option_text: str
    is_correct: bool
    rationale: str


class MathsEvaluateResponse(BaseModel):
    question_id: str
    selected_option_id: Optional[str] = None
    correct_option_id: str
    is_correct: bool
    is_unanswered: bool = False
    score_percent: float
    explanation: str
    reference_solution: Optional[str] = None
    distractor_analysis: List[DistractorInfo] = Field(default_factory=list)
    deterministic_verification: Dict[str, Any] = Field(default_factory=dict)
    attempt_id: Optional[str] = None
    attempted_at: Optional[str] = None


class MathsSessionSubmitRequest(BaseModel):
    session_id: Optional[str] = None
    subject_id: str = "maths"
    topic_id: Optional[str] = None
    difficulty: Optional[str] = None
    answers: List[MathsEvaluateRequest]


class MathsSessionSubmitResponse(BaseModel):
    total_questions: int
    answered_count: int
    unanswered_count: int
    correct_count: int
    incorrect_count: int
    score_percent: float
    accuracy_percent: float
    results: List[MathsEvaluateResponse]
    weak_topics: List[Dict[str, Any]] = Field(default_factory=list)


class MathsWeakTopicReport(BaseModel):
    topic_id: str
    topic_title: str
    total_attempts: int
    correct_attempts: int
    accuracy_percent: float
    status: Literal["proficient", "needs_practice", "critical_review"]

