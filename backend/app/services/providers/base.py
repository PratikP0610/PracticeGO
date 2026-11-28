from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Literal, Optional

QuestionOrigin = Literal["cloud_ai", "local_ai", "local_template"]

@dataclass
class ProviderResult:
    """Standardized output from any question generation provider."""
    success: bool
    questions: List[Dict[str, Any]] = field(default_factory=list)
    provider_name: str = "unknown"
    model_identifier: str = "unknown"
    origin: QuestionOrigin = "local_template"
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: int = 0
    http_status: int = 200
    error_message: Optional[str] = None
    is_quota_error: bool = False
    is_auth_error: bool = False
    is_offline: bool = False
    is_timeout: bool = False
    code: Optional[str] = None

class AIProvider(ABC):
    """Abstract interface for question generation providers (Cloud AI, Local AI, Deterministic Fallback)."""

    @abstractmethod
    def is_available(self) -> bool:
        """Checks if the provider is currently configured and operational."""
        pass

    @abstractmethod
    def generate_questions(
        self,
        subject_id: str,
        topic_title: str,
        effective_text: str,
        difficulty: str,
        question_types: List[str],
        count: int,
        custom_instructions: Optional[str] = None
    ) -> ProviderResult:
        """Generates structured practice questions adhering to curriculum constraints."""
        pass

