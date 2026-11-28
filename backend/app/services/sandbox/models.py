"""
Data transfer objects and schemas for the practice execution engine.
"""

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field

ExecutionStatus = Literal[
    "accepted",
    "wrong_answer",
    "compilation_error",
    "runtime_error",
    "timeout",
    "output_limit_exceeded",
    "memory_limit_exceeded"
]

class TestCaseResult(BaseModel):
    case_index: int
    is_hidden: bool
    input: str
    expected_output: str
    actual_output: Optional[str] = None
    passed: bool
    runtime_ms: int = 0
    memory_mb: float = 0.0
    error: Optional[str] = None

class EvaluationReport(BaseModel):
    status: ExecutionStatus
    is_correct: bool
    score_percent: float
    passed_count: int
    total_count: int
    total_runtime_ms: int
    peak_memory_mb: float
    test_results: List[TestCaseResult] = []
    compilation_error: Optional[str] = None
    runtime_error: Optional[str] = None

class PracticeExecutionRequest(BaseModel):
    question_id: str
    code: str
    language: Literal["java", "javascript"]
    custom_inputs: Optional[List[str]] = None

class PracticeSubmissionRequest(BaseModel):
    question_id: str
    code: str
    language: Literal["java", "javascript"]

class PracticeSubmissionResponse(BaseModel):
    attempt_id: str
    question_id: str
    subject_id: str
    is_correct: bool
    score_percent: float
    passed_test_cases: int
    total_test_cases: int
    status: ExecutionStatus
    total_runtime_ms: int
    peak_memory_mb: float
    test_results: List[TestCaseResult] = []
    compilation_error: Optional[str] = None
    error_message: Optional[str] = None
    attempted_at: str

