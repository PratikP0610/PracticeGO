import os
import json
import logging
import inspect
import time
from uuid import uuid4
from datetime import datetime, timezone
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple, Set

from app.database.connection import Database, db as default_db
from app.database.repositories.topics import TopicsRepository
from app.database.repositories.questions import QuestionsRepository
from app.database.repositories.api_ledger import ApiLedgerRepository
from app.database.repositories.documents import DocumentsRepository
from app.services.ocr_review_service import OCRReviewService
from app.services.syllabus_parser import is_admin_boilerplate
from app.services.keychain import keychain_service
from app.services.question_validator import question_validator
from app.services.cancellation import cancellation_manager
from app.services.idempotency import (
    idempotency_manager,
    compute_request_fingerprint,
    IdempotencyConflictError,
    IdempotencyParameterMismatchError
)
from app.services.providers.base import AIProvider, ProviderResult, QuestionOrigin
from app.services.providers.gemini_provider import GeminiProvider
from app.services.providers.ollama_provider import OllamaProvider
from app.services.providers.template_provider import TemplateProvider
from app.schemas.question_generation import (
    QuestionGenerationRequest,
    QuestionGenerationResponse,
    GeneratedQuestionItem,
    GeneratedTestCaseItem,
    QuestionReviewRequest,
    QuestionReviewResponse
)
from app.models.schemas import QuestionCreate, TestCaseBase, QuestionBankCreate

logger = logging.getLogger("practicego.question_generation")

class QuestionGenerationError(Exception):
    """Base exception for question generation failures."""
    pass

class UngroundedGenerationError(QuestionGenerationError):
    """Raised when question generation is requested on topics without approved material or scope."""
    pass

class InsufficientApprovedSourceMaterialError(UngroundedGenerationError):
    """Raised when an approved topic has no approved student source text or effective chunks."""
    pass

class QuotaExceededError(QuestionGenerationError):
    """Raised when free-tier daily AI request budget is exhausted."""
    pass

class SubjectConstraintError(QuestionGenerationError):
    """Raised when requested question type violates subject-specific curriculum constraints."""
    pass

class QuestionValidationError(QuestionGenerationError):
    """Raised when generated questions fail strict quality, syntax, or subject constraints."""
    pass

class GenerationTimeoutError(QuestionGenerationError):
    """Raised when generation request to AI provider times out."""
    pass

@dataclass
class GenerationAccountingTracker:
    """Stage 2B accurate request accounting tracking independent counts across sub-batches and top-ups."""
    requested_count: int = 0
    received_count: int = 0
    validated_count: int = 0
    rejected_count: int = 0
    duplicate_count: int = 0
    persisted_count: int = 0
    remaining_count: int = 0
    provider_attempt_count: int = 0

class ServiceUnavailableError(QuestionGenerationError):
    """Raised when the AI provider service is unavailable (e.g. 502, 503, network unreachable)."""
    pass

class ProviderConfigurationError(QuestionGenerationError):
    """Raised when provider configuration or credentials are missing or invalid."""
    pass

class GenerationCancelledError(QuestionGenerationError):
    """Raised when student cooperatively cancels question generation."""
    pass

class QuestionGenerationService:
    """
    Authoritative Phase 4 Question Generation Engine:
    - Grounds questions strictly in student-approved academic topics and effective text.
    - Explicitly blocks unreviewed machine OCR or unconfirmed suggestions.
    - Tiered provider architecture: Gemini (Cloud AI), Ollama (Local AI), Deterministic (Local Template).
    - Quota-aware with atomic application daily limit and provider quota enforcement.
    - Canonical learning_status ('not_started', 'currently_learning', 'learned', 'mastered') preserved strictly.
    - Zero execution of arbitrary code; static AST & syntax verification.
    """

    def __init__(
        self,
        database: Database | None = None,
        gemini_provider: Optional[AIProvider] = None,
        template_provider: Optional[AIProvider] = None,
        ollama_provider: Optional[AIProvider] = None
    ):
        self.db = database or default_db
        self.topics_repo = TopicsRepository(self.db)
        self.questions_repo = QuestionsRepository(self.db)
        self.ledger_repo = ApiLedgerRepository(self.db)
        self.docs_repo = DocumentsRepository(self.db)
        self.review_service = OCRReviewService(self.db)

        # Gemini 3.8 Flash is the exclusive AI provider for PracticeGO
        self.gemini_provider = gemini_provider or GeminiProvider(
            model="gemini-3.8-flash",
            thinking_level="LOW",
            timeout_sec=90.0
        )
        self.template_provider = template_provider or TemplateProvider()
        self.ollama_provider = ollama_provider or OllamaProvider()
        self.cancellation_manager = cancellation_manager
        self.idempotency_manager = idempotency_manager

    def _map_db_question_to_generated_item(self, q: dict[str, Any]) -> GeneratedQuestionItem:
        prov_note = q.get("provenance_note")
        grounding_prov = {}
        if prov_note and isinstance(prov_note, str):
            try:
                grounding_prov = json.loads(prov_note)
            except Exception:
                grounding_prov = {}
        elif isinstance(prov_note, dict):
            grounding_prov = prov_note

        tc_list = []
        for tc in q.get("test_cases", []):
            tc_list.append(GeneratedTestCaseItem(
                input=tc.get("input", ""),
                expected_output=tc.get("expected_output", ""),
                is_hidden=bool(tc.get("is_hidden", False)),
                sort_order=int(tc.get("sort_order", 1))
            ))

        return GeneratedQuestionItem(
            id=q["id"],
            subject_id=q["subject_id"],
            topic_id=q["topic_id"],
            subtopic_id=q.get("subtopic_id"),
            title=q["title"],
            problem_statement=q["problem_statement"],
            type=q["type"],
            difficulty=q["difficulty"],
            starter_code=q.get("starter_code"),
            reference_solution=q.get("reference_solution"),
            time_complexity=q.get("time_complexity"),
            space_complexity=q.get("space_complexity"),
            hints=q.get("hints", []) if isinstance(q.get("hints"), list) else [],
            explanation=q.get("explanation"),
            correct_option_id=q.get("correct_option_id"),
            mcq_options=q.get("mcq_options", []) if isinstance(q.get("mcq_options"), list) else [],
            examples=q.get("examples", []) if isinstance(q.get("examples"), list) else [],
            constraints=q.get("constraints", []) if isinstance(q.get("constraints"), list) else [],
            test_cases=tc_list,
            grounding_provenance=grounding_prov,
            provenance=q.get("provenance", "ai_generated"),
            question_origin=q.get("question_origin", "cloud_ai"),
            verification_status=q.get("verification_status", "pending_review")
        )

    def generate_questions(self, request: QuestionGenerationRequest) -> QuestionGenerationResponse:
        t0 = time.perf_counter()
        total_deadline_sec = float(os.getenv("PRACTICEGO_TOTAL_GENERATION_DEADLINE_SEC", "180.0"))
        clean_subject = request.subject_id.strip().lower()

        # Register request for cooperative cancellation
        self.cancellation_manager.register_request(request.client_request_id)

        try:
            return self._execute_generation(request, t0, total_deadline_sec, clean_subject)
        finally:
            self.cancellation_manager.cleanup(request.client_request_id)

    def _execute_generation(
        self,
        request: QuestionGenerationRequest,
        t0: float,
        total_deadline_sec: float,
        clean_subject: str
    ) -> QuestionGenerationResponse:
        # 1. Validate Subject Scope
        valid_subjects = {"ips", "webdev", "maths"}
        if clean_subject not in valid_subjects:
            raise ValueError(f"Subject '{clean_subject}' is invalid. Must be one of: {sorted(list(valid_subjects))}")

        # 2. Validate Topics Existence and Scope
        conn = self.db.get_connection()
        topic_placeholders = ",".join("?" for _ in request.topic_ids)
        query = f"SELECT * FROM topics WHERE id IN ({topic_placeholders}) AND subject_id = ?;"
        cursor = conn.execute(query, (*request.topic_ids, clean_subject))
        found_topics = [dict(r) for r in cursor.fetchall()]

        if not found_topics:
            raise UngroundedGenerationError(
                f"None of the requested topic IDs exist in subject '{clean_subject}'. "
                "Questions can only be generated from student-approved topics."
            )

        # 2b. Validate document_id if provided (PDF-First AI workflow)
        if request.document_id:
            clean_doc_id = request.document_id.strip()
            cur = conn.execute("SELECT id, subject_id, filename FROM documents WHERE id = ?;", (clean_doc_id,))
            doc_row = cur.fetchone()
            if not doc_row:
                raise ValueError(f"Selected document '{clean_doc_id}' does not exist.")
            if doc_row[1] != clean_subject:
                raise ValueError(f"Document '{doc_row[2]}' belongs to subject '{doc_row[1]}', not '{clean_subject}'.")

        # 3. Retrieve Grounding Context & Effective Material Text
        # Checks document_topic_links, document_subtopic_links, document_chunks, and student corrections
        grounding_data = self._gather_grounding_context(
            found_topics,
            request.subtopic_ids,
            target_document_id=request.document_id
        )

        effective_excerpt = self._build_effective_prompt_excerpt(grounding_data)
        has_approved_material = bool(effective_excerpt.strip())

        if not has_approved_material and not request.allow_general_knowledge:
            if request.idempotency_key:
                self.idempotency_manager.mark_failed_or_cancelled(request.idempotency_key)
            raise InsufficientApprovedSourceMaterialError(
                f"insufficient_approved_source_material: Topic(s) '{', '.join(t['title'] for t in found_topics)}' "
                "have no student-approved academic source material. PracticeGO requires questions to be grounded in verified "
                "academic lecture notes or textbooks. Enable allow_general_knowledge to generate ungrounded curriculum questions."
            )

        # 4. Enforce Subject-Specific Curriculum Requirements
        question_types = self._resolve_question_types(clean_subject, request.question_types)

        # 4b. Check Idempotency Cache (zero provider calls, zero quota deductions on hit)
        fp: Optional[str] = None
        if request.idempotency_key:
            fp = compute_request_fingerprint(
                subject_id=clean_subject,
                topic_ids=request.topic_ids,
                subtopic_ids=request.subtopic_ids,
                document_id=request.document_id,
                difficulty=request.difficulty,
                target_count=request.target_count,
                custom_instructions=request.custom_instructions,
                allow_general_knowledge=request.allow_general_knowledge,
                question_types=question_types
            )
            existing_bank_id = self.idempotency_manager.check_and_start(
                request.idempotency_key, fp, database=self.db
            )
            if existing_bank_id:
                cached_questions_raw = self.questions_repo.get_questions(question_bank_id=existing_bank_id)
                if cached_questions_raw:
                    cached_items = [self._map_db_question_to_generated_item(q) for q in reversed(cached_questions_raw)]
                    updated_quota = self.ledger_repo.get_today_usage("gemini-3.8-flash")
                    logger.info(
                        "AUDIT: Idempotency cache hit for key %s (bank=%s, count=%d). Zero provider calls dispatched.",
                        request.idempotency_key, existing_bank_id, len(cached_items)
                    )
                    return QuestionGenerationResponse(
                        batch_id=f"batch_{request.idempotency_key.strip()}",
                        question_bank_id=existing_bank_id,
                        subject_id=clean_subject,
                        total_generated=len(cached_items),
                        questions=cached_items,
                        quota_status=updated_quota,
                        provider_used="gemini",
                        model_used="gemini-3.8-flash",
                        generation_mode="cloud_ai",
                        requested_count=request.target_count,
                        successful_count=len(cached_items),
                        failed_count=0,
                        is_partial=False,
                        cancelled=False,
                        error_message=None,
                        status="completed",
                        received_count=len(cached_items),
                        validated_count=len(cached_items),
                        rejected_count=0,
                        duplicate_count=0,
                        persisted_count=len(cached_items),
                        remaining_count=max(0, request.target_count - len(cached_items)),
                        provider_attempt_count=0
                    )

        # 5. Resolve Provider and Enforce Atomic Quota Ledger
        if request.idempotency_key:
            batch_id = f"batch_{request.idempotency_key.strip()}"
            question_bank_id = f"qb_{request.idempotency_key.strip()}"
        else:
            batch_id = f"batch_gen_{uuid4().hex[:12]}"
            question_bank_id = f"qb_gen_{uuid4().hex[:12]}"

        try:
            provider, model_name, provider_mode_used = self._select_provider(
                request.provider_mode,
                explicit_consent=request.cloud_consent
            )
        except Exception:
            if request.idempotency_key:
                self.idempotency_manager.mark_failed_or_cancelled(request.idempotency_key)
            raise

        # For cloud AI, enforce daily application quota atomically before dispatch
        ledger_record_id: Optional[str] = None
        if provider_mode_used == "cloud_ai":
            allowed, ledger_record_id, quota_status = self.ledger_repo.check_and_reserve_quota(
                provider="gemini",
                model_identifier=model_name,
                endpoint="/api/v1/questions/generate",
                batch_id=batch_id
            )
            if not allowed:
                if request.idempotency_key:
                    self.idempotency_manager.mark_failed_or_cancelled(request.idempotency_key)
                raise QuotaExceededError(
                    f"Daily AI generation quota exhausted ({quota_status['requests_used_today']}/{quota_status['requests_limit_daily']} requests used today). "
                    "PracticeGO enforces zero paid cloud API charges."
                )

        # 6. Dispatch Generation to Provider (with bounded sub-batching: single call if target_count <= 4, chunks of 3 if > 4)
        primary_topic = found_topics[0]
        origin: QuestionOrigin = provider_mode_used if (provider_mode_used in ("cloud_ai", "local_template")) else "cloud_ai"
        if not has_approved_material and request.allow_general_knowledge:
            origin = "general_knowledge"

        if request.target_count <= 4:
            chunk_sizes = [request.target_count]
        else:
            remaining = request.target_count
            chunk_sizes = []
            while remaining > 0:
                take = min(3, remaining)
                chunk_sizes.append(take)
                remaining -= take

        tracker = GenerationAccountingTracker(requested_count=request.target_count)
        seen_titles: Set[str] = set()
        seen_statements: Set[str] = set()
        all_persisted_items: List[GeneratedQuestionItem] = []
        total_prompt_tokens = 0
        total_completion_tokens = 0
        bank_created = False
        last_result: Optional[ProviderResult] = None
        last_error_message: Optional[str] = None
        cancelled_by_user = False
        timed_out_cumulative = False

        for sub_idx, chunk_size in enumerate(chunk_sizes, start=1):
            # Checkpoint 1: Cancellation check before sub-batch
            if self.cancellation_manager.is_cancelled(request.client_request_id):
                logger.info(
                    "AUDIT: Cooperative cancellation detected before sub-batch %d (request=%s). Aborting remaining sub-batches.",
                    sub_idx, request.client_request_id
                )
                last_error_message = f"Question generation cancelled by student before sub-batch {sub_idx}."
                cancelled_by_user = True
                break

            # Checkpoint 2: Cumulative deadline check before sub-batch
            elapsed = time.perf_counter() - t0
            remaining_budget = total_deadline_sec - elapsed
            if remaining_budget <= 10.0:
                logger.warning(
                    "AUDIT: Cumulative generation deadline reached (elapsed=%.1fs, budget=%.1fs). Aborting remaining sub-batches.",
                    elapsed, total_deadline_sec
                )
                last_error_message = f"Total generation deadline exceeded ({int(total_deadline_sec)}s). Remaining sub-batches aborted."
                timed_out_cumulative = True
                break

            sub_batch_timeout = min(120.0, max(5.0, remaining_budget - 2.0))
            tracker.provider_attempt_count += 1

            try:
                sig = inspect.signature(provider.generate_questions)
                kwargs = {
                    "subject_id": clean_subject,
                    "topic_title": primary_topic["title"],
                    "effective_text": effective_excerpt,
                    "difficulty": request.difficulty,
                    "question_types": question_types,
                    "count": chunk_size,
                    "custom_instructions": request.custom_instructions
                }
                has_var_keyword = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
                if "sub_batch_index" in sig.parameters or has_var_keyword:
                    kwargs["sub_batch_index"] = sub_idx
                if "timeout_sec" in sig.parameters or has_var_keyword:
                    kwargs["timeout_sec"] = sub_batch_timeout

                c_res = provider.generate_questions(**kwargs)
            except Exception as e:
                logger.error("Provider execution raised unexpected exception in sub-batch %d: %s", sub_idx, e)
                c_res = ProviderResult(
                    success=False,
                    provider_name=provider_mode_used,
                    model_identifier=model_name,
                    origin=origin,
                    http_status=500,
                    error_message=str(e)
                )

            last_result = c_res
            if not c_res.success:
                last_error_message = c_res.error_message
                logger.warning("Sub-batch %d (%d questions) failed: %s", sub_idx, chunk_size, c_res.error_message)
                break

            # Checkpoint 3: Cancellation check immediately after provider returns, before validation & persistence
            if self.cancellation_manager.is_cancelled(request.client_request_id):
                logger.info(
                    "AUDIT: Cooperative cancellation detected after sub-batch %d HTTP return (request=%s). Discarding uncommitted questions.",
                    sub_idx, request.client_request_id
                )
                last_error_message = f"Question generation cancelled by student during sub-batch {sub_idx}. Uncommitted questions discarded."
                cancelled_by_user = True
                break

            total_prompt_tokens += c_res.prompt_tokens
            total_completion_tokens += c_res.completion_tokens
            if c_res.questions:
                tracker.received_count += len(c_res.questions)

            # Map & enrich this chunk
            chunk_items = self._map_and_enrich_questions(
                batch_id=batch_id,
                subject_id=clean_subject,
                topics=found_topics,
                raw_questions=c_res.questions,
                grounding_data=grounding_data,
                difficulty=request.difficulty,
                provider_name=c_res.provider_name,
                model_name=c_res.model_identifier,
                origin=origin,
                has_approved_material=has_approved_material,
                start_index=len(all_persisted_items)
            )

            # Validate and deduplicate this chunk
            try:
                validated_chunk = self._validate_and_deduplicate(
                    clean_subject,
                    chunk_items,
                    seen_titles=seen_titles,
                    seen_statements=seen_statements,
                    tracker=tracker,
                    question_bank_id=question_bank_id
                )
            except QuestionValidationError as ve:
                logger.warning("Sub-batch %d validation rejected all candidates: %s", sub_idx, ve)
                last_error_message = str(ve)
                validated_chunk = []

            # Checkpoint 4: Cancellation check immediately before persistence
            if self.cancellation_manager.is_cancelled(request.client_request_id):
                logger.info(
                    "AUDIT: Cooperative cancellation detected before sub-batch %d persistence (request=%s). Discarding uncommitted questions.",
                    sub_idx, request.client_request_id
                )
                last_error_message = f"Question generation cancelled by student before sub-batch {sub_idx} persistence."
                cancelled_by_user = True
                break

            # Persist only up to remaining needed count
            needed = request.target_count - len(all_persisted_items)
            to_persist = validated_chunk[:needed] if needed > 0 else []

            if to_persist:
                try:
                    bank_created = self._persist_sub_batch_questions(
                        batch_id=batch_id,
                        question_bank_id=question_bank_id,
                        subject_id=clean_subject,
                        difficulty=request.difficulty,
                        topics=found_topics,
                        questions=to_persist,
                        bank_created=bank_created,
                        client_request_id=request.client_request_id
                    )
                    all_persisted_items.extend(to_persist)
                except Exception as pe:
                    logger.error("AUDIT: Persistence transaction failed in sub-batch %d: %s", sub_idx, pe)
                    last_error_message = f"Database persistence failure: {pe}"

            # Stop further sub-batches if requested target count is already satisfied
            if len(all_persisted_items) >= request.target_count:
                logger.info(
                    "AUDIT: Target question count reached (%d/%d). Terminating sub-batch loop.",
                    len(all_persisted_items), request.target_count
                )
                break

        # 6B. Bounded Missing-Question Top-Up Phase
        # Trigger top-up when provider calls were successful, but target_count is not yet reached
        # (due to validation failures, duplicate candidates, or provider under-returning candidates).
        max_top_up_attempts = 2
        top_up_attempt = 0
        should_top_up = (
            last_result is not None
            and last_result.success
            and len(all_persisted_items) < request.target_count
            and not cancelled_by_user
            and not timed_out_cumulative
        )

        while (
            should_top_up
            and len(all_persisted_items) < request.target_count
            and top_up_attempt < max_top_up_attempts
            and not cancelled_by_user
            and not timed_out_cumulative
        ):
            # Checkpoint 1: Cancellation check before top-up attempt
            if self.cancellation_manager.is_cancelled(request.client_request_id):
                logger.info(
                    "AUDIT: Cooperative cancellation detected before top-up attempt %d (request=%s).",
                    top_up_attempt + 1, request.client_request_id
                )
                cancelled_by_user = True
                last_error_message = f"Question generation cancelled by student before top-up attempt {top_up_attempt + 1}."
                break

            # Checkpoint 2: Cumulative deadline check before top-up attempt
            elapsed = time.perf_counter() - t0
            remaining_budget = total_deadline_sec - elapsed
            if remaining_budget <= 10.0:
                logger.warning(
                    "AUDIT: Cumulative generation deadline reached before top-up attempt %d (elapsed=%.1fs, budget=%.1fs).",
                    top_up_attempt + 1, elapsed, total_deadline_sec
                )
                timed_out_cumulative = True
                last_error_message = f"Total generation deadline exceeded ({int(total_deadline_sec)}s) during top-up."
                break

            # Checkpoint 3: Do not attempt top-up if provider encountered quota or auth error
            if last_result and (
                last_result.is_quota_error
                or last_result.http_status == 429
                or getattr(last_result, "code", None) == "GEMINI_INVALID_KEY"
            ):
                logger.warning("AUDIT: Skipping top-up due to non-retryable provider error (quota/auth).")
                break

            missing = request.target_count - len(all_persisted_items)
            top_up_count = min(3, missing)
            sub_batch_timeout = min(120.0, max(5.0, remaining_budget - 2.0))
            top_up_attempt += 1

            logger.info(
                "AUDIT: Dispatching top-up attempt %d for %d missing questions (persisted=%d/%d).",
                top_up_attempt, top_up_count, len(all_persisted_items), request.target_count
            )

            tracker.provider_attempt_count += 1
            try:
                sig = inspect.signature(provider.generate_questions)
                kwargs = {
                    "subject_id": clean_subject,
                    "topic_title": primary_topic["title"],
                    "effective_text": effective_excerpt,
                    "difficulty": request.difficulty,
                    "question_types": question_types,
                    "count": top_up_count,
                    "custom_instructions": request.custom_instructions
                }
                has_var_keyword = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
                if "sub_batch_index" in sig.parameters or has_var_keyword:
                    kwargs["sub_batch_index"] = len(chunk_sizes) + top_up_attempt
                if "timeout_sec" in sig.parameters or has_var_keyword:
                    kwargs["timeout_sec"] = sub_batch_timeout

                c_res = provider.generate_questions(**kwargs)
            except Exception as e:
                logger.error("Provider execution raised unexpected exception in top-up attempt %d: %s", top_up_attempt, e)
                c_res = ProviderResult(
                    success=False,
                    provider_name=provider_mode_used,
                    model_identifier=model_name,
                    origin=origin,
                    http_status=500,
                    error_message=str(e)
                )

            last_result = c_res
            if not c_res.success:
                last_error_message = c_res.error_message
                logger.warning("Top-up attempt %d (%d questions) failed: %s", top_up_attempt, top_up_count, c_res.error_message)
                break

            # Cancellation check immediately after provider return
            if self.cancellation_manager.is_cancelled(request.client_request_id):
                cancelled_by_user = True
                last_error_message = f"Question generation cancelled by student during top-up attempt {top_up_attempt}."
                break

            total_prompt_tokens += c_res.prompt_tokens
            total_completion_tokens += c_res.completion_tokens
            if c_res.questions:
                tracker.received_count += len(c_res.questions)

            # Map & enrich top-up questions
            top_up_items = self._map_and_enrich_questions(
                batch_id=batch_id,
                subject_id=clean_subject,
                topics=found_topics,
                raw_questions=c_res.questions,
                grounding_data=grounding_data,
                difficulty=request.difficulty,
                provider_name=c_res.provider_name,
                model_name=c_res.model_identifier,
                origin=origin,
                has_approved_material=has_approved_material,
                start_index=len(all_persisted_items)
            )

            # Validate & deduplicate top-up items
            try:
                validated_top_up = self._validate_and_deduplicate(
                    clean_subject,
                    top_up_items,
                    seen_titles=seen_titles,
                    seen_statements=seen_statements,
                    tracker=tracker,
                    question_bank_id=question_bank_id
                )
            except QuestionValidationError as ve:
                logger.warning("Top-up attempt %d validation rejected all candidates: %s", top_up_attempt, ve)
                last_error_message = str(ve)
                validated_top_up = []

            # Checkpoint: Cancellation check before top-up persistence
            if self.cancellation_manager.is_cancelled(request.client_request_id):
                cancelled_by_user = True
                last_error_message = f"Question generation cancelled by student before top-up attempt {top_up_attempt} persistence."
                break

            needed = request.target_count - len(all_persisted_items)
            to_persist_top_up = validated_top_up[:needed] if needed > 0 else []

            if to_persist_top_up:
                try:
                    bank_created = self._persist_sub_batch_questions(
                        batch_id=batch_id,
                        question_bank_id=question_bank_id,
                        subject_id=clean_subject,
                        difficulty=request.difficulty,
                        topics=found_topics,
                        questions=to_persist_top_up,
                        bank_created=bank_created,
                        client_request_id=request.client_request_id
                    )
                    all_persisted_items.extend(to_persist_top_up)
                except Exception as pe:
                    logger.error("AUDIT: Persistence transaction failed in top-up %d: %s", top_up_attempt, pe)
                    last_error_message = f"Database persistence failure: {pe}"

            if len(all_persisted_items) >= request.target_count:
                logger.info(
                    "AUDIT: Target question count satisfied after top-up attempt %d (%d/%d).",
                    top_up_attempt, len(all_persisted_items), request.target_count
                )
                break

        # After sub-batch and top-up loops: evaluate overall result
        tracker.persisted_count = len(all_persisted_items)
        tracker.remaining_count = max(0, request.target_count - tracker.persisted_count)

        if tracker.persisted_count >= request.target_count:
            status = "completed"
        elif tracker.persisted_count > 0:
            status = "partial"
        else:
            status = "failed"

        latency_ms = int((time.perf_counter() - t0) * 1000)

        def _make_response(is_partial_flag: bool, cancelled_flag: bool) -> QuestionGenerationResponse:
            updated_quota = self.ledger_repo.get_today_usage(model_name)
            return QuestionGenerationResponse(
                batch_id=batch_id,
                question_bank_id=question_bank_id,
                subject_id=clean_subject,
                total_generated=tracker.persisted_count,
                questions=all_persisted_items,
                quota_status=updated_quota,
                provider_used=last_result.provider_name if last_result else "gemini",
                model_used=model_name,
                generation_mode=origin,
                requested_count=tracker.requested_count,
                successful_count=tracker.persisted_count,
                failed_count=tracker.remaining_count,
                is_partial=is_partial_flag,
                cancelled=cancelled_flag,
                error_message=last_error_message if (is_partial_flag or cancelled_flag) else None,
                status=status,
                received_count=tracker.received_count,
                validated_count=tracker.validated_count,
                rejected_count=tracker.rejected_count,
                duplicate_count=tracker.duplicate_count,
                persisted_count=tracker.persisted_count,
                remaining_count=tracker.remaining_count,
                provider_attempt_count=tracker.provider_attempt_count
            )

        # Handle cooperative cancellation outcome
        if cancelled_by_user:
            if all_persisted_items:
                if request.idempotency_key and fp:
                    self.idempotency_manager.mark_completed(request.idempotency_key, fp, question_bank_id, database=self.db)
                if ledger_record_id:
                    self.ledger_repo.finalize_call(
                        record_id=ledger_record_id,
                        http_status=200,
                        latency_ms=latency_ms,
                        prompt_tokens=total_prompt_tokens,
                        completion_tokens=total_completion_tokens,
                        is_quota_error=False,
                        error_message=f"Partial (Cancelled): {tracker.persisted_count}/{request.target_count} questions preserved. {last_error_message}"
                    )
                return _make_response(is_partial_flag=True, cancelled_flag=True)
            else:
                if request.idempotency_key:
                    self.idempotency_manager.mark_failed_or_cancelled(request.idempotency_key)
                if ledger_record_id:
                    self.ledger_repo.finalize_call(
                        record_id=ledger_record_id,
                        http_status=400,
                        latency_ms=latency_ms,
                        prompt_tokens=total_prompt_tokens,
                        completion_tokens=total_completion_tokens,
                        is_quota_error=False,
                        error_message=last_error_message or "Question generation cancelled by student."
                    )
                raise GenerationCancelledError(last_error_message or "Question generation cancelled by student.")

        # Handle cumulative deadline outcome
        if timed_out_cumulative:
            if all_persisted_items:
                if request.idempotency_key and fp:
                    self.idempotency_manager.mark_completed(request.idempotency_key, fp, question_bank_id, database=self.db)
                if ledger_record_id:
                    self.ledger_repo.finalize_call(
                        record_id=ledger_record_id,
                        http_status=200,
                        latency_ms=latency_ms,
                        prompt_tokens=total_prompt_tokens,
                        completion_tokens=total_completion_tokens,
                        is_quota_error=False,
                        error_message=f"Partial (Deadline): {tracker.persisted_count}/{request.target_count} questions generated. {last_error_message}"
                    )
                return _make_response(is_partial_flag=True, cancelled_flag=False)
            else:
                if request.idempotency_key:
                    self.idempotency_manager.mark_failed_or_cancelled(request.idempotency_key)
                if ledger_record_id:
                    self.ledger_repo.finalize_call(
                        record_id=ledger_record_id,
                        http_status=504,
                        latency_ms=latency_ms,
                        prompt_tokens=total_prompt_tokens,
                        completion_tokens=total_completion_tokens,
                        is_quota_error=False,
                        error_message=last_error_message
                    )
                raise GenerationTimeoutError(last_error_message or f"Total generation deadline exceeded ({int(total_deadline_sec)}s).")

        # Standard Case 1: Partial or complete success (at least one question persisted)
        if all_persisted_items:
            is_partial_flag = (status == "partial")
            if request.idempotency_key and fp:
                self.idempotency_manager.mark_completed(request.idempotency_key, fp, question_bank_id, database=self.db)

            if ledger_record_id:
                self.ledger_repo.finalize_call(
                    record_id=ledger_record_id,
                    http_status=200,
                    latency_ms=latency_ms,
                    prompt_tokens=total_prompt_tokens,
                    completion_tokens=total_completion_tokens,
                    is_quota_error=False,
                    error_message=f"Partial: {tracker.persisted_count}/{request.target_count} questions generated. Later attempt failed: {last_error_message}" if is_partial_flag else None
                )

            return _make_response(is_partial_flag=is_partial_flag, cancelled_flag=False)

        # Standard Case 2: Zero questions persisted (the first sub-batch failed)
        if request.idempotency_key:
            self.idempotency_manager.mark_failed_or_cancelled(request.idempotency_key)

        err_msg = last_error_message or (last_result.error_message if last_result else "Generation failed.")
        if ledger_record_id:
            self.ledger_repo.finalize_call(
                record_id=ledger_record_id,
                http_status=last_result.http_status if last_result and last_result.http_status else 500,
                latency_ms=latency_ms,
                prompt_tokens=total_prompt_tokens,
                completion_tokens=total_completion_tokens,
                is_quota_error=last_result.is_quota_error if last_result else False,
                error_message=err_msg
            )

        if last_result:
            if last_result.is_quota_error or last_result.http_status == 429:
                raise QuotaExceededError(err_msg or "Daily AI generation quota exceeded.")
            if last_result.is_timeout or last_result.http_status == 504:
                if getattr(last_result, "code", None) == "NETWORK_UNAVAILABLE" or getattr(last_result, "is_offline", False):
                    raise ServiceUnavailableError(err_msg or "Network connection to AI provider unavailable.")
                raise GenerationTimeoutError(err_msg or "Generation request timed out.")
            if last_result.http_status in (502, 503) or getattr(last_result, "code", None) == "NETWORK_UNAVAILABLE":
                raise ServiceUnavailableError(err_msg or "AI provider service is temporarily unavailable.")
            if getattr(last_result, "code", None) == "GEMINI_INVALID_KEY":
                raise ProviderConfigurationError(err_msg)

        if last_error_message and "validation" in last_error_message.lower():
            raise QuestionValidationError(last_error_message)

        raise QuestionGenerationError(f"Generation failed: {err_msg}")

    # =========================================================================
    # Student Question Review & Approval Workflow
    # =========================================================================
    def review_question(self, question_id: str, request: QuestionReviewRequest) -> QuestionReviewResponse:
        """
        Executes student acceptance, editing, or rejection of generated practice questions.
        STRICT CANONICAL INVARIANT: This action MUST NOT mutate topics.learning_status.
        """
        conn = self.db.get_connection()
        q_row = conn.execute("SELECT * FROM questions WHERE id = ?;", (question_id,)).fetchone()
        if not q_row:
            raise ValueError(f"Question '{question_id}' not found.")

        current_q = dict(q_row)
        action = request.action

        with self.db.transaction() as tx_conn:
            if action == "accept":
                tx_conn.execute(
                    "UPDATE questions SET verification_status = 'verified' WHERE id = ?;",
                    (question_id,)
                )
                msg = f"Question '{question_id}' approved and verified into question bank."
                new_status = "verified"

            elif action == "edit":
                # Apply student modifications
                fields_to_update = ["verification_status = 'verified'"]
                params: list[Any] = []

                if request.edited_problem_statement is not None:
                    fields_to_update.append("problem_statement = ?")
                    params.append(request.edited_problem_statement)
                if request.edited_starter_code is not None:
                    fields_to_update.append("starter_code = ?")
                    params.append(request.edited_starter_code)
                if request.edited_reference_solution is not None:
                    fields_to_update.append("reference_solution = ?")
                    params.append(request.edited_reference_solution)
                if request.edited_mcq_options is not None:
                    fields_to_update.append("mcq_options = ?")
                    params.append(json.dumps(request.edited_mcq_options))
                if request.edited_correct_option_id is not None:
                    fields_to_update.append("correct_option_id = ?")
                    params.append(request.edited_correct_option_id)
                if request.edited_explanation is not None:
                    fields_to_update.append("explanation = ?")
                    params.append(request.edited_explanation)

                params.append(question_id)
                set_clause = ", ".join(fields_to_update)
                tx_conn.execute(f"UPDATE questions SET {set_clause} WHERE id = ?;", params)
                msg = f"Question '{question_id}' edited and verified."
                new_status = "verified"

            elif action == "reject":
                tx_conn.execute(
                    "UPDATE questions SET verification_status = 'flagged' WHERE id = ?;",
                    (question_id,)
                )
                msg = f"Question '{question_id}' flagged and rejected from active practice sets."
                new_status = "flagged"

            else:
                raise ValueError(f"Unsupported review action '{action}'. Must be accept, edit, or reject.")

        updated = self.questions_repo.get_by_id(question_id)
        return QuestionReviewResponse(
            question_id=question_id,
            action_taken=action,
            verification_status=new_status,
            message=msg,
            question=updated
        )

    # =========================================================================
    # Internal Helpers: Grounding & Provenance
    # =========================================================================
    @staticmethod
    def _is_pure_boilerplate(text: str) -> bool:
        """Determines if text consists predominantly of administrative metadata or boilerplate."""
        if not text or not text.strip():
            return True
        lines = [line.strip() for line in text.strip().splitlines() if line.strip()]
        if not lines:
            return True
        boilerplate_lines = sum(1 for line in lines if is_admin_boilerplate(line))
        if boilerplate_lines == 0:
            return False
        if (boilerplate_lines / len(lines)) >= 0.6:
            return True
        non_bp_text = " ".join(l for l in lines if not is_admin_boilerplate(l))
        if len(non_bp_text.strip()) < 40:
            return True
        return False

    def _gather_grounding_context(
        self,
        topics: List[Dict[str, Any]],
        subtopic_ids: List[str],
        target_document_id: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """
        Retrieves student-approved source materials and effective text chunks.
        Strictly excludes unreviewed OCR text, unconfirmed machine suggestions, and administrative boilerplate.
        If target_document_id is provided, grounding is restricted exclusively to that PDF.
        """
        conn = self.db.get_connection()
        grounding_records = []

        for top in topics:
            tid = top["id"]
            topic_title = top["title"]

            # 1. Fetch subtopics under this topic
            sub_cur = conn.execute(
                "SELECT id, title FROM subtopics WHERE topic_id = ? ORDER BY sort_order ASC;",
                (tid,)
            )
            subtopics = [dict(r) for r in sub_cur.fetchall()]
            subtopic_titles = [s["title"] for s in subtopics]

            # 2. Query document_topic_links
            links_cur = conn.execute(
                """
                SELECT dtl.document_id, dtl.source_pages, dtl.source_chunk_ids, dtl.source_snippet,
                       d.filename
                FROM document_topic_links dtl
                JOIN documents d ON dtl.document_id = d.id
                WHERE dtl.topic_id = ?;
                """,
                (tid,)
            )
            links = [dict(r) for r in links_cur.fetchall()]
            if target_document_id:
                links = [l for l in links if l["document_id"] == target_document_id]

            # 3. Query document_subtopic_links
            sub_query = """
                SELECT dsl.document_id, dsl.source_page, dsl.source_chunk_id, dsl.raw_text,
                       d.filename, s.id as subtopic_id, s.title as subtopic_title
                FROM subtopics s
                JOIN document_subtopic_links dsl ON s.id = dsl.subtopic_id
                JOIN documents d ON dsl.document_id = d.id
                WHERE s.topic_id = ?;
            """
            sub_links_cur = conn.execute(sub_query, (tid,))
            sub_links = [dict(r) for r in sub_links_cur.fetchall()]
            if target_document_id:
                sub_links = [sl for sl in sub_links if sl["document_id"] == target_document_id]

            # Collect unique document IDs relevant for this topic
            doc_map: Dict[str, Dict[str, Any]] = {}
            for l in links:
                doc_map[l["document_id"]] = {
                    "document_id": l["document_id"],
                    "filename": l.get("filename"),
                    "source_pages": l.get("source_pages"),
                    "source_snippet": l.get("source_snippet")
                }
            for sl in sub_links:
                did = sl["document_id"]
                if did not in doc_map:
                    doc_map[did] = {
                        "document_id": did,
                        "filename": sl.get("filename"),
                        "source_pages": "[]",
                        "source_snippet": sl.get("raw_text")
                    }

            # If target_document_id specified and not in doc_map, query documents table to add entry
            if target_document_id and target_document_id not in doc_map:
                d_row = conn.execute("SELECT id, filename FROM documents WHERE id = ?;", (target_document_id,)).fetchone()
                if d_row:
                    doc_map[target_document_id] = {
                        "document_id": target_document_id,
                        "filename": d_row[1],
                        "source_pages": "[]",
                        "source_snippet": ""
                    }

            doc_contexts = []
            for doc_id, doc_info in doc_map.items():
                try:
                    effective_chunks = self.review_service.get_effective_chunks_for_document(doc_id)
                except Exception:
                    effective_chunks = []

                if not effective_chunks:
                    try:
                        c_rows = conn.execute(
                            "SELECT id, page_number, content FROM document_chunks WHERE document_id = ? ORDER BY chunk_index ASC;",
                            (doc_id,)
                        ).fetchall()
                        effective_chunks = [dict(r) for r in c_rows]
                    except Exception:
                        effective_chunks = []

                source_pages_raw = doc_info.get("source_pages") or "[]"
                try:
                    pages_list = json.loads(source_pages_raw) if isinstance(source_pages_raw, str) else []
                except Exception:
                    pages_list = []

                # Add pages from subtopic links if present
                for sl in sub_links:
                    if sl["document_id"] == doc_id and sl.get("source_page"):
                        sp = sl["source_page"]
                        if sp not in pages_list:
                            pages_list.append(sp)

                matched_content: List[str] = []
                if pages_list and effective_chunks:
                    for c in effective_chunks:
                        if c.get("page_number") in pages_list:
                            content = c.get("content", "").strip()
                            if content and not self._is_pure_boilerplate(content):
                                matched_content.append(content)

                # If no non-boilerplate content matched yet, search chunks matching topic or subtopics
                if not matched_content and effective_chunks:
                    for c in effective_chunks:
                        content = c.get("content", "").strip()
                        if content and not self._is_pure_boilerplate(content):
                            c_lower = content.lower()
                            if topic_title.lower() in c_lower or any(st.lower() in c_lower for st in subtopic_titles):
                                matched_content.append(content)

                # Fallback to first few non-boilerplate chunks if still empty and document is target
                if not matched_content and effective_chunks and target_document_id:
                    for c in effective_chunks:
                        content = c.get("content", "").strip()
                        if content and not self._is_pure_boilerplate(content):
                            matched_content.append(content)
                            if len(matched_content) >= 3:
                                break

                # Also check student-reviewed corrections from material_ocr_corrections
                corrected_texts = self._get_approved_corrections_text(doc_id, pages_list)
                if corrected_texts:
                    for ct in corrected_texts:
                        if ct and not self._is_pure_boilerplate(ct):
                            matched_content.append(ct)

                effective_text = "\n\n".join(matched_content) if matched_content else (doc_info.get("source_snippet") or "")
                if self._is_pure_boilerplate(effective_text):
                    effective_text = ""

                doc_contexts.append({
                    "document_id": doc_id,
                    "filename": doc_info.get("filename"),
                    "source_pages": pages_list,
                    "source_snippet": doc_info.get("source_snippet"),
                    "effective_material_text": effective_text.strip()
                })

            grounding_records.append({
                "topic_id": tid,
                "topic_title": top["title"],
                "unit_title": top.get("unit_title"),
                "chapter_title": top.get("chapter_title"),
                "description": top.get("description"),
                "documents": doc_contexts
            })

        return grounding_records

    def _get_approved_corrections_text(self, document_id: str, pages: List[int]) -> List[str]:
        """Queries material_ocr_corrections for student-accepted or edited texts."""
        conn = self.db.get_connection()
        # Verify if migration 006 table exists
        cur = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='material_ocr_corrections';")
        if not cur.fetchone():
            return []

        try:
            query = """
                SELECT c.corrected_text
                FROM material_ocr_corrections c
                JOIN material_ocr_runs r ON c.ocr_run_id = r.id
                WHERE r.document_id = ? AND c.action IN ('accept', 'edit');
            """
            rows = conn.execute(query, (document_id,)).fetchall()
            return [r[0] for r in rows if r[0]]
        except Exception:
            return []

    def _build_effective_prompt_excerpt(self, grounding_data: List[Dict[str, Any]]) -> str:
        """Assembles approved effective text chunks for provider prompts."""
        pieces: list[str] = []
        for g in grounding_data:
            for d in g.get("documents", []):
                text = d.get("effective_material_text", "").strip()
                if text:
                    clean_lines = [
                        line for line in text.splitlines()
                        if not is_admin_boilerplate(line.strip())
                    ]
                    clean_text = "\n".join(clean_lines).strip()
                    if clean_text and not self._is_pure_boilerplate(clean_text):
                        pieces.append(f"Source: {d.get('filename', 'Document')}\n{clean_text}")
        return "\n\n---\n\n".join(pieces[:4])

    def _is_cloud_consent_granted(self) -> bool:
        from app.database.repositories.settings import SettingsRepository
        repo = SettingsRepository(self.db)
        val = repo.get("cloud_ai_consent", "false")
        return val.lower() in ("true", "1")

    def _select_provider(self, mode: str, explicit_consent: Optional[bool] = None) -> Tuple[AIProvider, str, str]:
        """Resolves the provider based on requested mode, explicit student consent, and runtime availability."""
        has_consent = explicit_consent if explicit_consent is not None else self._is_cloud_consent_granted()

        if mode in ("cloud_ai", "auto"):
            if not has_consent:
                raise QuestionGenerationError(
                    "Cloud AI generation is disabled. Explicit student consent is required before study material "
                    "can be transmitted to Google Gemini 3.8 Flash. Please enable Cloud AI in application settings."
                )
            if not self.gemini_provider.is_available():
                raise ProviderConfigurationError(
                    "Cloud AI provider (Gemini 3.8 Flash) is not available or API key is unconfigured in Keychain. "
                    "Please configure your Gemini API key in application settings."
                )
            return self.gemini_provider, "gemini-3.8-flash", "cloud_ai"

        elif mode == "local_ai":
            raise QuestionGenerationError(
                "Local AI (Qwen/Ollama) has been retired in PracticeGO. Qwen 3.5 9B belongs exclusively to Carbon. "
                "Gemini 3.8 Flash is the exclusive AI model for PracticeGO. Please switch provider mode to Gemini cloud generation with student consent."
            )

        elif mode == "local_template":
            return self.template_provider, "deterministic-curriculum-v1", "local_template"

        else:
            raise QuestionGenerationError(
                f"Unsupported provider mode: '{mode}'. PracticeGO uses Gemini 3.8 Flash ('cloud_ai')."
            )

    def _resolve_question_types(self, subject_id: str, requested_types: Optional[List[str]]) -> List[str]:
        if subject_id == "maths":
            if requested_types and any(t != "mcq" for t in requested_types):
                logger.info("Mathematics only supports MCQ in Phase 4. Enforcing MCQ-only constraint.")
            return ["mcq"]
        elif subject_id in {"ips", "webdev"}:
            valid_types = {"coding", "tracing", "debugging"}
            if requested_types:
                filtered = [t for t in requested_types if t in valid_types]
                return filtered if filtered else ["coding"]
            return ["coding", "tracing", "debugging"]
        return ["coding"]

    # =========================================================================
    # Internal Helpers: Validation & Quality Gate
    # =========================================================================
    def _map_and_enrich_questions(
        self,
        batch_id: str,
        subject_id: str,
        topics: List[Dict[str, Any]],
        raw_questions: List[Dict[str, Any]],
        grounding_data: List[Dict[str, Any]],
        difficulty: str,
        provider_name: str,
        model_name: str,
        origin: QuestionOrigin,
        has_approved_material: bool,
        start_index: int = 0
    ) -> List[GeneratedQuestionItem]:
        items: List[GeneratedQuestionItem] = []
        num_topics = len(topics)
        now_iso = datetime.now(timezone.utc).isoformat()

        for idx, raw in enumerate(raw_questions):
            topic = topics[idx % num_topics]
            q_id = f"q_gen_{uuid4().hex[:12]}"
            q_num = start_index + idx + 1

            # Locate source document provenance
            topic_grounding = next((g for g in grounding_data if g["topic_id"] == topic["id"]), None)
            prov_meta: Dict[str, Any] = {
                "subject_id": subject_id,
                "topic_id": topic["id"],
                "topic_title": topic["title"],
                "generation_provider": provider_name,
                "generation_model": model_name,
                "question_origin": origin,
                "generation_timestamp": now_iso,
                "is_material_grounded": has_approved_material,
                "validation_status": "valid"
            }

            if topic_grounding and topic_grounding.get("documents"):
                d0 = topic_grounding["documents"][0]
                prov_meta["source_document_id"] = d0.get("document_id")
                prov_meta["source_filename"] = d0.get("filename")
                prov_meta["source_pages"] = d0.get("source_pages", [1])
                prov_meta["source_snippet"] = d0.get("source_snippet")

            # Parse test cases
            test_cases_list: List[GeneratedTestCaseItem] = []
            for tc_idx, tc_raw in enumerate(raw.get("test_cases", [])):
                if isinstance(tc_raw, dict):
                    test_cases_list.append(GeneratedTestCaseItem(
                        input=str(tc_raw.get("input", "")),
                        expected_output=str(tc_raw.get("expected_output", "")),
                        is_hidden=bool(tc_raw.get("is_hidden", False)),
                        sort_order=tc_raw.get("sort_order", tc_idx + 1)
                    ))

            # Parse MCQ options
            mcq_opts: List[Dict[str, str]] = []
            for opt in raw.get("mcq_options", []):
                if isinstance(opt, dict) and "id" in opt and "text" in opt:
                    mcq_opts.append({"id": str(opt["id"]), "text": str(opt["text"])})

            q_type = raw.get("type", "coding" if subject_id != "maths" else "mcq")

            item = GeneratedQuestionItem(
                id=q_id,
                subject_id=subject_id,
                topic_id=topic["id"],
                title=raw.get("title", f"{topic['title']}: Practice Question {q_num}"),
                problem_statement=raw.get("problem_statement", ""),
                type=q_type,
                difficulty=difficulty, # type: ignore
                starter_code=raw.get("starter_code"),
                reference_solution=raw.get("reference_solution"),
                time_complexity=raw.get("time_complexity", "O(N)"),
                space_complexity=raw.get("space_complexity", "O(1)"),
                hints=raw.get("hints", []),
                explanation=raw.get("explanation"),
                correct_option_id=raw.get("correct_option_id"),
                mcq_options=mcq_opts,
                examples=raw.get("examples", []),
                constraints=raw.get("constraints", []),
                test_cases=test_cases_list,
                grounding_provenance=prov_meta,
                provenance="ai_generated",
                question_origin=origin,
                verification_status="pending_review"
            )
            items.append(item)

        return items

    def _validate_and_deduplicate(
        self,
        subject_id: str,
        items: List[GeneratedQuestionItem],
        seen_titles: Optional[Set[str]] = None,
        seen_statements: Optional[Set[str]] = None,
        tracker: Optional[GenerationAccountingTracker] = None,
        question_bank_id: Optional[str] = None
    ) -> List[GeneratedQuestionItem]:
        conn = self.db.get_connection()
        validated: List[GeneratedQuestionItem] = []
        validation_errors: List[str] = []

        if seen_titles is None:
            seen_titles = set()
        if seen_statements is None:
            seen_statements = set()

        for item in items:
            norm_title = (item.title or "").strip().lower()
            norm_stmt = (item.problem_statement or "").strip().lower()

            # 1. Duplicate Detection within this generation request
            # (across sub-batches or during top-up)
            is_dup = False
            if norm_title in seen_titles:
                is_dup = True
            elif question_bank_id:
                dup_cur = conn.execute(
                    "SELECT id FROM questions WHERE question_bank_id = ? AND LOWER(title) = ?;",
                    (question_bank_id, norm_title)
                )
                if dup_cur.fetchone():
                    is_dup = True

            if is_dup:
                logger.info("AUDIT: Duplicate question detected and discarded: '%s'", item.title)
                if tracker:
                    tracker.duplicate_count += 1
                continue

            # If question matches an existing question in SQLite from a PREVIOUS session on this topic,
            # assign a variant suffix so it remains distinct without colliding or being discarded
            orig_title_norm = norm_title
            old_cur = conn.execute(
                "SELECT id, title FROM questions WHERE topic_id = ? AND LOWER(title) = ?;",
                (item.topic_id, norm_title)
            )
            if old_cur.fetchone():
                item.title = f"{item.title} (Variant {uuid4().hex[:4]})"
                norm_title = item.title.strip().lower()

            # 2. Subject-specific syntax checks and semantic verification
            report = question_validator.validate_question(item.model_dump(), subject_id)
            if not report.is_valid:
                err_msg = f"Generated {subject_id} question '{item.title}' failed validation: {'; '.join(report.structural_errors)}"
                logger.warning("AUDIT: Granular item validation rejected single question: %s", err_msg)
                validation_errors.append(err_msg)
                if tracker:
                    tracker.rejected_count += 1
                continue

            # Invariant: Only record seen titles and statements for questions that passed validation
            seen_titles.add(norm_title)
            if norm_stmt:
                seen_statements.add(norm_stmt)

            # Record detailed validation outcomes in provenance
            item.grounding_provenance["validation_status"] = report.structural_status
            item.grounding_provenance["structural_validity"] = report.structural_status
            item.grounding_provenance["structural_errors"] = report.structural_errors
            item.grounding_provenance["semantic_correctness_status"] = report.semantic_status
            item.grounding_provenance["semantic_notes"] = report.semantic_notes

            if tracker:
                tracker.validated_count += 1

            validated.append(item)

        # If zero questions were valid and validation errors were encountered,
        # raise QuestionValidationError so caller receives accurate validation error message
        if not validated and validation_errors:
            raise QuestionValidationError(validation_errors[0])

        return validated

    def _validate_ips_java(self, item: GeneratedQuestionItem) -> None:
        report = question_validator.validate_java_question(item.model_dump())
        if not report.is_valid:
            raise QuestionValidationError(
                f"Generated ips question '{item.title}' failed validation: {'; '.join(report.structural_errors)}"
            )

    def _validate_webdev_js(self, item: GeneratedQuestionItem) -> None:
        report = question_validator.validate_javascript_question(item.model_dump())
        if not report.is_valid:
            raise QuestionValidationError(
                f"Generated webdev question '{item.title}' failed validation: {'; '.join(report.structural_errors)}"
            )

    def _validate_maths_mcq(self, item: GeneratedQuestionItem) -> None:
        report = question_validator.validate_maths_mcq_question(item.model_dump())
        if not report.is_valid:
            raise QuestionValidationError(
                f"Generated maths question '{item.title}' failed validation: {'; '.join(report.structural_errors)}"
            )

    # =========================================================================
    # Internal Helpers: Persistence
    # =========================================================================
    def _persist_sub_batch_questions(
        self,
        batch_id: str,
        question_bank_id: str,
        subject_id: str,
        difficulty: str,
        topics: List[Dict[str, Any]],
        questions: List[GeneratedQuestionItem],
        bank_created: bool,
        client_request_id: Optional[str] = None
    ) -> bool:
        """
        Atomically persists a sub-batch of generated questions into the question bank.
        Creates the question bank record on the first sub-batch if not already created.
        STRICT REQUIREMENT: Never mutates topics.learning_status or subtopics.learning_status.
        """
        with self.db.transaction():
            if client_request_id and self.cancellation_manager.is_cancelled(client_request_id):
                logger.info("AUDIT: Cancellation detected inside persistence transaction lock; skipping persistence.")
                return bank_created

            if not bank_created:
                conn = self.db.get_connection()
                existing_bank = conn.execute(
                    "SELECT id FROM question_banks WHERE id = ?;", (question_bank_id,)
                ).fetchone()
                if not existing_bank:
                    topic_titles = ", ".join(t["title"] for t in topics[:3])
                    bank_title = f"AI Practice: {topic_titles} ({difficulty.capitalize()})"

                    bank = QuestionBankCreate(
                        id=question_bank_id,
                        subject_id=subject_id,
                        topic_id=topics[0]["id"] if len(topics) == 1 else None,
                        title=bank_title,
                        difficulty=difficulty, # type: ignore
                        provenance="ai_generated"
                    )
                    self.questions_repo.create_bank(bank)
                bank_created = True

            for q in questions:
                q_create = QuestionCreate(
                    id=q.id,
                    subject_id=q.subject_id,
                    question_bank_id=question_bank_id,
                    topic_id=q.topic_id,
                    subtopic_id=q.subtopic_id,
                    title=q.title,
                    problem_statement=q.problem_statement,
                    type=q.type,
                    difficulty=q.difficulty,
                    starter_code=q.starter_code,
                    reference_solution=q.reference_solution,
                    time_complexity=q.time_complexity,
                    space_complexity=q.space_complexity,
                    hints=q.hints,
                    explanation=q.explanation,
                    correct_option_id=q.correct_option_id,
                    mcq_options=q.mcq_options,
                    examples=q.examples,
                    constraints=q.constraints,
                    provenance="ai_generated",
                    provenance_note=json.dumps(q.grounding_provenance),
                    verification_status=q.verification_status,
                    test_cases=[
                        TestCaseBase(
                            input=tc.input,
                            expected_output=tc.expected_output,
                            is_hidden=tc.is_hidden,
                            sort_order=tc.sort_order
                        )
                        for tc in q.test_cases
                    ]
                )
                self.questions_repo.create_question(q_create)

        logger.info(
            "AUDIT: Persisted sub-batch of %d questions in bank %s (batch=%s, subject=%s)",
            len(questions),
            question_bank_id,
            batch_id,
            subject_id
        )
        return bank_created

    def _persist_generation_batch(
        self,
        batch_id: str,
        question_bank_id: str,
        subject_id: str,
        difficulty: str,
        topics: List[Dict[str, Any]],
        questions: List[GeneratedQuestionItem]
    ) -> None:
        """
        Atomically persists generated question bank and questions.
        STRICT REQUIREMENT: Never mutates topics.learning_status or subtopics.learning_status.
        """
        self._persist_sub_batch_questions(
            batch_id=batch_id,
            question_bank_id=question_bank_id,
            subject_id=subject_id,
            difficulty=difficulty,
            topics=topics,
            questions=questions,
            bank_created=False
        )
