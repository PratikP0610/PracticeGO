"""
Retired Ollama Provider for PracticeGO.
In accordance with the supervisor directive:
- Qwen 3.5 9B / Ollama belongs strictly to Carbon.
- PracticeGO uses Gemini 3.8 Flash exclusively.
- This adapter is retained solely as a disabled placeholder to prevent execution and return actionable errors.
- Never executes or contacts Ollama from PracticeGO.
"""

import logging
from typing import Any, Dict, List, Optional
from app.services.providers.base import AIProvider, ProviderResult

logger = logging.getLogger("practicego.providers.ollama")


class OllamaProvider(AIProvider):
    """
    Deprecated provider in PracticeGO.
    Qwen 3.5 9B belongs to Carbon and must not be used or contacted by PracticeGO.
    """

    def __init__(self, model: str = "qwen3.5:9b", timeout_sec: float = 45.0):
        self.model = model
        self.timeout_sec = timeout_sec

    def is_available(self) -> bool:
        """Always returns False in PracticeGO as local AI generation is decommissioned."""
        return False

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
        logger.warning("Attempted invocation of retired Ollama provider in PracticeGO.")
        return ProviderResult(
            success=False,
            provider_name="ollama",
            model_identifier=self.model,
            origin="local_ai",
            http_status=410,
            error_message=(
                "Local AI (Qwen/Ollama) is retired in PracticeGO. "
                "Qwen 3.5 9B belongs exclusively to Carbon. "
                "Gemini 3.8 Flash is the exclusive AI model for PracticeGO. "
                "Please configure a Gemini API key and enable student cloud consent in settings."
            ),
            is_offline=True
        )
