"""
PracticeGO Mathematics MCQ Engine Package (Phase 6).
Provides deterministic verification, distractor analysis, attempt logging, and session scoring.
"""

from app.services.maths.models import (
    MathsMCQOption,
    MathsPracticeQuestion,
    MathsEvaluateRequest,
    MathsEvaluateResponse,
    MathsSessionSubmitRequest,
    MathsSessionSubmitResponse,
    MathsWeakTopicReport,
)
from app.services.maths.verifier import DeterministicMathsVerifier
from app.services.maths.engine import MathsMCQService

__all__ = [
    "MathsMCQOption",
    "MathsPracticeQuestion",
    "MathsEvaluateRequest",
    "MathsEvaluateResponse",
    "MathsSessionSubmitRequest",
    "MathsSessionSubmitResponse",
    "MathsWeakTopicReport",
    "DeterministicMathsVerifier",
    "MathsMCQService",
]

