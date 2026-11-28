import json
import logging
import time
from typing import Any, Dict, List, Optional
import httpx

from app.services.keychain import keychain_service
from app.services.providers.base import AIProvider, ProviderResult

logger = logging.getLogger("practicego.providers.gemini")

GEMINI_API_URL_TEMPLATE = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
VALID_THINKING_LEVELS = {"LOW", "MEDIUM", "HIGH"}


class GeminiProvider(AIProvider):
    """
    Cloud AI Provider for Google Gemini 3.8 Flash.
    - Model ID: gemini-3.8-flash (exclusive AI engine for PracticeGO).
    - ThinkingConfig: thinkingLevel configured (default MEDIUM; valid: LOW, MEDIUM, HIGH).
    - Deprecated sampling parameters (temperature, topP, topK) and unsupported fields omitted.
    - Credentials stored exclusively in macOS Keychain / Protected Vault via KeychainService.
    - Zero leaks of API credentials in logs, exceptions, or payloads.
    - Authoritative credential-state & Google error classification engine.
    """

    def __init__(
        self,
        model: str = "gemini-3.8-flash",
        thinking_level: str = "MEDIUM",
        timeout_sec: float = 120.0
    ):
        self.model = model
        normalized_level = thinking_level.strip().upper()
        if normalized_level == "MINIMAL":
            raise ValueError(
                "Invalid thinkingLevel: 'MINIMAL' is not supported by gemini-3.8-flash. "
                "Valid levels are LOW, MEDIUM, HIGH."
            )
        if normalized_level not in VALID_THINKING_LEVELS:
            raise ValueError(
                f"Invalid thinkingLevel '{thinking_level}'. "
                f"Valid levels for gemini-3.8-flash are: {sorted(list(VALID_THINKING_LEVELS))}."
            )
        self.thinking_level = normalized_level
        self.timeout_sec = timeout_sec

    def is_available(self) -> bool:
        """Returns True if a valid API key exists in the Keychain or Vault."""
        return keychain_service.has_api_key()

    def classify_google_error(
        self,
        status_code: int,
        response_text: str,
        latency_ms: int,
        cred_source: str
    ) -> Dict[str, Any]:
        """
        Authoritative Google API error parser and classifier.
        Inspects complete JSON response: HTTP status, code, status, message, QuotaFailure details, and RetryInfo.
        Distinguishes:
        - GEMINI_API_KEY_INVALID (400 invalid argument / 401 / 403)
        - GEMINI_QUOTA_EXCEEDED (429: daily requests vs RPM vs TPM vs spend)
        - MODEL_UNAVAILABLE (404 / 503)
        - GEMINI_API_ERROR (500 / other)
        """
        err_obj: Dict[str, Any] = {}
        try:
            parsed = json.loads(response_text)
            err_obj = parsed.get("error", {}) if isinstance(parsed, dict) else {}
        except Exception:
            pass

        raw_msg = err_obj.get("message", response_text[:200])
        google_status = err_obj.get("status", "")
        details = err_obj.get("details", [])

        # 1. Quota Exhaustion (HTTP 429)
        if status_code == 429 or google_status == "RESOURCE_EXHAUSTED":
            quota_type = "generic_quota"
            retry_delay_str: Optional[str] = None
            violation_desc: Optional[str] = None
            quota_metric: Optional[str] = None
            quota_limit_val: Optional[str] = None

            for d in details:
                if isinstance(d, dict):
                    if d.get("@type") == "type.googleapis.com/google.rpc.QuotaFailure":
                        violations = d.get("violations", [])
                        if violations and isinstance(violations[0], dict):
                            v = violations[0]
                            violation_desc = v.get("description")
                            quota_metric = v.get("quotaMetric")
                            quota_limit_val = v.get("quotaValue")
                            desc_lower = (violation_desc or "").lower()
                            metric_lower = (quota_metric or "").lower()
                            if "day" in desc_lower or "per day" in desc_lower or "daily" in desc_lower or "requests" in metric_lower:
                                quota_type = "daily_requests"
                            elif "minute" in desc_lower or "rpm" in desc_lower:
                                quota_type = "rate_limit_rpm"
                            elif "token" in desc_lower or "tpm" in desc_lower:
                                quota_type = "token_limit_tpm"
                            elif "spend" in desc_lower or "billing" in desc_lower or "budget" in desc_lower:
                                quota_type = "spend_limit"
                    elif d.get("@type") == "type.googleapis.com/google.rpc.RetryInfo":
                        retry_delay_str = d.get("retryDelay")

            # Fallback message analysis if details were missing
            msg_lower = raw_msg.lower()
            if quota_type == "generic_quota":
                if "per day" in msg_lower or "daily" in msg_lower or "free tier" in msg_lower:
                    quota_type = "daily_requests"
                elif "minute" in msg_lower or "rpm" in msg_lower:
                    quota_type = "rate_limit_rpm"
                elif "token" in msg_lower or "tpm" in msg_lower:
                    quota_type = "token_limit_tpm"

            # Build human-readable, actionable message
            if quota_type == "daily_requests":
                clean_msg = f"Gemini API quota or rate limit exceeded: Google Free Tier daily request limit reached for {self.model} ({quota_limit_val or '20'} requests/day)."
                if retry_delay_str:
                    clean_msg += f" Resets in {retry_delay_str}."
            elif quota_type == "rate_limit_rpm":
                clean_msg = f"Gemini API quota or rate limit exceeded: Google Gemini rate limit exceeded (requests per minute). Please wait briefly before retrying."
            elif quota_type == "token_limit_tpm":
                clean_msg = f"Gemini API quota or rate limit exceeded: Google Gemini token rate limit exceeded (tokens per minute). Please retry shortly."
            elif quota_type == "spend_limit":
                clean_msg = f"Gemini API quota or rate limit exceeded: Google Cloud project quota or spend budget exceeded."
            else:
                first_line = raw_msg.strip().split("\n")[0]
                clean_msg = f"Gemini API quota or rate limit exceeded: {first_line}"

            return {
                "success": False,
                "code": "GEMINI_QUOTA_EXCEEDED",
                "has_key": True,
                "credential_source": cred_source,
                "model": self.model,
                "latency_ms": latency_ms,
                "http_status": 429,
                "is_quota_error": True,
                "is_auth_error": False,
                "quota_type": quota_type,
                "retry_delay": retry_delay_str,
                "error_message": clean_msg,
                "raw_google_error": {
                    "status": google_status,
                    "violation": violation_desc,
                    "metric": quota_metric,
                    "limit": quota_limit_val
                }
            }

        # 2. Key Invalid or Unauthorized (400 with invalid argument / 401 / 403)
        msg_lower = raw_msg.lower()
        is_invalid_key = (
            status_code in (401, 403)
            or "api key not valid" in msg_lower
            or "invalid api key" in msg_lower
            or "api_key_invalid" in msg_lower
            or google_status in ("UNAUTHENTICATED", "PERMISSION_DENIED")
        )
        if is_invalid_key:
            return {
                "success": False,
                "code": "GEMINI_API_KEY_INVALID",
                "has_key": True,
                "credential_source": cred_source,
                "model": self.model,
                "latency_ms": latency_ms,
                "http_status": status_code,
                "is_quota_error": False,
                "is_auth_error": True,
                "error_message": "Google Gemini API key is invalid or unauthorized. Please verify your API key in Settings."
            }

        # 3. Model Not Found or Unavailable (404 / 503)
        if status_code == 404 or "not found" in msg_lower:
            return {
                "success": False,
                "code": "MODEL_UNAVAILABLE",
                "has_key": True,
                "credential_source": cred_source,
                "model": self.model,
                "latency_ms": latency_ms,
                "http_status": 404,
                "is_quota_error": False,
                "is_auth_error": False,
                "error_message": f"Model '{self.model}' was not found or is not enabled for this project."
            }
        if status_code == 503:
            return {
                "success": False,
                "code": "MODEL_UNAVAILABLE",
                "has_key": True,
                "credential_source": cred_source,
                "model": self.model,
                "latency_ms": latency_ms,
                "http_status": 503,
                "is_quota_error": False,
                "is_auth_error": False,
                "error_message": f"Google Gemini 3.8 Flash service is temporarily overloaded (HTTP 503). Please retry in a few moments."
            }

        # 4. Generic Upstream Error
        return {
            "success": False,
            "code": "GEMINI_API_ERROR",
            "has_key": True,
            "credential_source": cred_source,
            "model": self.model,
            "latency_ms": latency_ms,
            "http_status": status_code,
            "is_quota_error": False,
            "is_auth_error": False,
            "error_message": f"Google Gemini API returned HTTP {status_code}: {raw_msg[:160]}"
        }

    def test_connection(self, candidate_api_key: Optional[str] = None) -> Dict[str, Any]:
        """
        Executes an authoritative live probe to Google Gemini 3.8 Flash.
        Verifies:
        - Whether a key is configured (or tests candidate_api_key if supplied)
        - Exact credential source origin
        - Google API authentication & reachability
        - Quota availability vs quota exhaustion (with metric, quota_type, and retryDelay)
        - Network connectivity vs quota errors
        """
        if candidate_api_key and candidate_api_key.strip():
            api_key = candidate_api_key.strip()
            cred_source = "transient_test"
        else:
            api_key, cred_source = keychain_service.get_active_credential()

        # Authoritative check: No key configured
        if not api_key:
            return {
                "success": False,
                "code": "GEMINI_API_KEY_MISSING",
                "has_key": False,
                "credential_source": "none",
                "model": self.model,
                "latency_ms": 0,
                "http_status": None,
                "is_quota_error": False,
                "is_auth_error": True,
                "error_message": "Gemini API key is not configured. Please enter and save your API key in Settings."
            }

        url = GEMINI_API_URL_TEMPLATE.format(model=self.model)
        headers = {
            "x-goog-api-key": api_key,
            "Content-Type": "application/json"
        }
        payload = {
            "contents": [
                {
                    "role": "user",
                    "parts": [{"text": "Respond with JSON: {\"status\": \"ok\"}"}]
                }
            ],
            "generationConfig": {
                "responseMimeType": "application/json",
                "thinkingConfig": {"thinkingLevel": "LOW"},
                "maxOutputTokens": 20
            }
        }

        t0 = time.perf_counter()
        try:
            timeout = httpx.Timeout(connect=10.0, read=35.0, write=10.0, pool=10.0)
            with httpx.Client(timeout=timeout) as client:
                response = client.post(url, headers=headers, json=payload)
                latency_ms = int((time.perf_counter() - t0) * 1000)

                if response.status_code == 200:
                    return {
                        "success": True,
                        "code": "GEMINI_AUTHENTICATED",
                        "has_key": True,
                        "credential_source": cred_source,
                        "model": self.model,
                        "latency_ms": latency_ms,
                        "http_status": 200,
                        "is_quota_error": False,
                        "is_auth_error": False,
                        "message": f"Connected to Google Gemini 3.8 Flash ({latency_ms}ms)."
                    }

                return self.classify_google_error(
                    status_code=response.status_code,
                    response_text=response.text,
                    latency_ms=latency_ms,
                    cred_source=cred_source
                )

        except httpx.TimeoutException:
            latency_ms = int((time.perf_counter() - t0) * 1000)
            return {
                "success": False,
                "code": "NETWORK_UNAVAILABLE",
                "has_key": True,
                "credential_source": cred_source,
                "model": self.model,
                "latency_ms": latency_ms,
                "http_status": None,
                "is_quota_error": False,
                "is_auth_error": False,
                "error_message": "Network timeout connecting to Google Gemini 3.8 Flash (35s). Please check your internet connection."
            }
        except (httpx.ConnectError, httpx.NetworkError) as e:
            latency_ms = int((time.perf_counter() - t0) * 1000)
            return {
                "success": False,
                "code": "NETWORK_UNAVAILABLE",
                "has_key": True,
                "credential_source": cred_source,
                "model": self.model,
                "latency_ms": latency_ms,
                "http_status": None,
                "is_quota_error": False,
                "is_auth_error": False,
                "error_message": f"Network connection failed ({type(e).__name__}): Unable to reach Google servers. Please check your internet connection."
            }
        except Exception as e:
            latency_ms = int((time.perf_counter() - t0) * 1000)
            return {
                "success": False,
                "code": "GEMINI_API_ERROR",
                "has_key": True,
                "credential_source": cred_source,
                "model": self.model,
                "latency_ms": latency_ms,
                "http_status": None,
                "is_quota_error": False,
                "is_auth_error": False,
                "error_message": f"Failed to test Gemini connection: {type(e).__name__}"
            }

    def generate_questions(
        self,
        subject_id: str,
        topic_title: str,
        effective_text: str,
        difficulty: str,
        question_types: List[str],
        count: int,
        custom_instructions: Optional[str] = None,
        sub_batch_index: int = 1,
        timeout_sec: Optional[float] = None
    ) -> ProviderResult:
        api_key, cred_source = keychain_service.get_active_credential()
        if not api_key:
            return ProviderResult(
                success=False,
                provider_name="gemini",
                model_identifier=self.model,
                origin="cloud_ai",
                http_status=401,
                error_message="Gemini API key is not configured in Keychain or Vault. Please configure your key in Settings.",
                is_offline=True,
                is_auth_error=True,
                is_quota_error=False,
                code="GEMINI_API_KEY_MISSING"
            )

        system_instruction = (
            "You are an academic question generator for PracticeGO, an academic learning system.\n"
            "Rules:\n"
            "1. Ground all questions strictly in the provided study material excerpt.\n"
            "2. Subject constraints:\n"
            "   - 'ips': Java programming ONLY. Questions must be coding, tracing, or debugging. "
            "Both starter_code and reference_solution must be enclosed in 'public class Solution' with identical method signatures. "
            "starter_code must provide a clean method skeleton with necessary imports (e.g. import java.util.*;) and a placeholder body "
            "(e.g. throw new UnsupportedOperationException(\"TODO\");). "
            "reference_solution must be the complete, fully compilable working implementation with correct return statements. "
            "test_cases must be consistent with the declared method parameters and return type.\n"
            "   - 'webdev': JavaScript ONLY. Questions must use modern JS/DOM/Async standards.\n"
            "   - 'maths': Strictly Multiple Choice Questions (MCQ) ONLY. Must have exactly 4 options labeled A, B, C, D, a correct_option_id, and step-by-step mathematical explanation. test_cases must be empty.\n"
            "3. Output MUST be valid JSON adhering to the specified schema without markdown code fences."
        )

        user_prompt = (
            f"Generate {count} practice questions for Subject '{subject_id}' on Topic '{topic_title}'.\n"
            f"Difficulty: {difficulty}.\n"
            f"Requested Question Types: {', '.join(question_types)}.\n"
            f"Custom Instructions: {custom_instructions or 'None'}.\n\n"
            f"STUDENT-APPROVED STUDY MATERIAL EXCERPT:\n\"\"\"\n{effective_text}\n\"\"\"\n\n"
            "Return a JSON object with a single key 'questions' containing a list of question objects with fields:\n"
            "title, problem_statement, type, difficulty, starter_code, reference_solution, "
            "time_complexity, space_complexity, hints (list), explanation, correct_option_id (for mcq), "
            "mcq_options (list of {id, text}), test_cases (list of {input, expected_output, is_hidden, sort_order}).\n"
            "For Java ('ips') coding questions, ensure 'starter_code' and 'reference_solution' share the exact same method signature inside 'public class Solution', include all needed imports (like java.util.*), and have 'reference_solution' fully implemented."
        )

        payload = {
            "system_instruction": {
                "parts": [{"text": system_instruction}]
            },
            "contents": [
                {
                    "role": "user",
                    "parts": [{"text": user_prompt}]
                }
            ],
            "generationConfig": {
                "responseMimeType": "application/json",
                "thinkingConfig": {
                    "thinkingLevel": self.thinking_level
                }
            }
        }

        url = GEMINI_API_URL_TEMPLATE.format(model=self.model)
        headers = {
            "x-goog-api-key": api_key,
            "Content-Type": "application/json"
        }

        t0 = time.perf_counter()
        effective_timeout = timeout_sec if timeout_sec is not None else self.timeout_sec
        timeout = httpx.Timeout(connect=10.0, read=effective_timeout, write=10.0, pool=10.0)
        max_attempts = 3
        response = None

        try:
            for attempt in range(max_attempts):
                try:
                    with httpx.Client(timeout=timeout) as client:
                        response = client.post(url, headers=headers, json=payload)

                        # Retry on upstream server overload / transient errors
                        if response.status_code in (502, 503) and attempt < max_attempts - 1:
                            backoff = 2 ** attempt
                            logger.warning(
                                "Gemini API returned %d (upstream server load), retrying in %ds (attempt %d/%d)...",
                                response.status_code, backoff, attempt + 1, max_attempts
                            )
                            time.sleep(backoff)
                            continue
                        if response.status_code == 429:
                            # Quota failure must NOT be retried
                            break
                        break
                except (httpx.ConnectError, httpx.RemoteProtocolError) as e:
                    if attempt < max_attempts - 1:
                        backoff = 2 ** attempt
                        logger.warning("Gemini network error (%s), retrying in %ds...", type(e).__name__, backoff)
                        time.sleep(backoff)
                        continue
                    raise
                except httpx.ReadTimeout:
                    # Do NOT retry ambiguous generation read timeouts (Google may already be processing)
                    logger.warning(
                        "Gemini API read timeout after %.1fs on attempt %d/%d; not retrying to avoid duplicate processing.",
                        self.timeout_sec, attempt + 1, max_attempts
                    )
                    raise

            if response is None:
                raise RuntimeError("Failed to obtain response from Gemini API after retries.")

            latency_ms = int((time.perf_counter() - t0) * 1000)

            if response.status_code != 200:
                classification = self.classify_google_error(
                    status_code=response.status_code,
                    response_text=response.text,
                    latency_ms=latency_ms,
                    cred_source=cred_source
                )
                return ProviderResult(
                    success=False,
                    provider_name="gemini",
                    model_identifier=self.model,
                    origin="cloud_ai",
                    latency_ms=latency_ms,
                    http_status=response.status_code,
                    error_message=classification["error_message"],
                    is_quota_error=classification["is_quota_error"],
                    is_auth_error=classification["is_auth_error"],
                    code=classification["code"]
                )

            data = response.json()
            usage = data.get("usageMetadata", {})
            prompt_tokens = usage.get("promptTokenCount", len(user_prompt) // 4)
            completion_tokens = usage.get("candidatesTokenCount", 0)

            prompt_feedback = data.get("promptFeedback", {})
            if prompt_feedback.get("blockReason"):
                block_reason = prompt_feedback["blockReason"]
                logger.warning("Gemini blocked the request: %s", block_reason)
                return ProviderResult(
                    success=False,
                    provider_name="gemini",
                    model_identifier=self.model,
                    origin="cloud_ai",
                    latency_ms=latency_ms,
                    http_status=200,
                    error_message=f"Gemini blocked the request: {block_reason}",
                    code="GEMINI_API_ERROR"
                )

            candidates = data.get("candidates", [])
            if not candidates:
                return ProviderResult(
                    success=False,
                    provider_name="gemini",
                    model_identifier=self.model,
                    origin="cloud_ai",
                    latency_ms=latency_ms,
                    http_status=200,
                    error_message="Gemini returned no candidates.",
                    code="GEMINI_API_ERROR"
                )

            cand = candidates[0]
            finish_reason = cand.get("finishReason", "STOP")
            if finish_reason not in ("STOP", ""):
                if finish_reason == "SAFETY":
                    return ProviderResult(
                        success=False,
                        provider_name="gemini",
                        model_identifier=self.model,
                        origin="cloud_ai",
                        latency_ms=latency_ms,
                        http_status=200,
                        error_message="Gemini candidate was blocked by safety filters.",
                        code="GEMINI_API_ERROR"
                    )
                elif finish_reason == "MAX_TOKENS":
                    return ProviderResult(
                        success=False,
                        provider_name="gemini",
                        model_identifier=self.model,
                        origin="cloud_ai",
                        latency_ms=latency_ms,
                        http_status=200,
                        error_message="Gemini response was truncated due to output token limit.",
                        code="GEMINI_API_ERROR"
                    )
                else:
                    return ProviderResult(
                        success=False,
                        provider_name="gemini",
                        model_identifier=self.model,
                        origin="cloud_ai",
                        latency_ms=latency_ms,
                        http_status=200,
                        error_message=f"Gemini response ended with finishReason: {finish_reason}",
                        code="GEMINI_API_ERROR"
                    )

            content_parts = cand.get("content", {}).get("parts", [])
            if not content_parts:
                return ProviderResult(
                    success=False,
                    provider_name="gemini",
                    model_identifier=self.model,
                    origin="cloud_ai",
                    latency_ms=latency_ms,
                    http_status=200,
                    error_message="Gemini candidate contained no content parts.",
                    code="GEMINI_API_ERROR"
                )

            answer_parts = [
                p.get("text", "") for p in content_parts
                if not p.get("thought", False) and "text" in p
            ]
            if not answer_parts:
                answer_parts = [p.get("text", "") for p in content_parts if "text" in p]

            raw_text = "".join(answer_parts).strip()
            if not raw_text:
                return ProviderResult(
                    success=False,
                    provider_name="gemini",
                    model_identifier=self.model,
                    origin="cloud_ai",
                    latency_ms=latency_ms,
                    http_status=200,
                    error_message="Gemini returned an empty text response.",
                    code="GEMINI_API_ERROR"
                )

            if raw_text.startswith("```json"):
                raw_text = raw_text[7:]
            elif raw_text.startswith("```"):
                raw_text = raw_text[3:]
            if raw_text.endswith("```"):
                raw_text = raw_text[:-3]
            raw_text = raw_text.strip()

            parsed = json.loads(raw_text)
            questions_list = parsed.get("questions", []) if isinstance(parsed, dict) else parsed
            if not isinstance(questions_list, list):
                return ProviderResult(
                    success=False,
                    provider_name="gemini",
                    model_identifier=self.model,
                    origin="cloud_ai",
                    latency_ms=latency_ms,
                    http_status=502,
                    error_message="Malformed model output: 'questions' payload must be a JSON array.",
                    code="GEMINI_API_ERROR"
                )

            return ProviderResult(
                success=True,
                questions=questions_list,
                provider_name="gemini",
                model_identifier=self.model,
                origin="cloud_ai",
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                latency_ms=latency_ms,
                http_status=200,
                code="GEMINI_AUTHENTICATED"
            )

        except httpx.ReadTimeout:
            latency_ms = int((time.perf_counter() - t0) * 1000)
            logger.warning("Gemini API generation timed out after %.1fs (read timeout)", effective_timeout)
            return ProviderResult(
                success=False,
                provider_name="gemini",
                model_identifier=self.model,
                origin="cloud_ai",
                latency_ms=latency_ms,
                http_status=504,
                error_message=f"Gemini API generation timed out after {int(effective_timeout)}s. Please select a more specific topic or generate fewer questions.",
                is_offline=False,
                is_quota_error=False,
                is_timeout=True,
                code="GENERATION_TIMEOUT"
            )
        except httpx.ConnectTimeout:
            latency_ms = int((time.perf_counter() - t0) * 1000)
            logger.warning("Gemini API connection timed out (connect timeout)")
            return ProviderResult(
                success=False,
                provider_name="gemini",
                model_identifier=self.model,
                origin="cloud_ai",
                latency_ms=latency_ms,
                http_status=504,
                error_message="Could not establish connection to Google Gemini API (connection timed out).",
                is_offline=True,
                is_quota_error=False,
                is_timeout=True,
                code="NETWORK_UNAVAILABLE"
            )
        except httpx.TimeoutException:
            latency_ms = int((time.perf_counter() - t0) * 1000)
            logger.warning("Gemini API request timed out after %.1fs", effective_timeout)
            return ProviderResult(
                success=False,
                provider_name="gemini",
                model_identifier=self.model,
                origin="cloud_ai",
                latency_ms=latency_ms,
                http_status=504,
                error_message=f"Gemini API request timed out after {int(effective_timeout)}s.",
                is_offline=True,
                is_quota_error=False,
                is_timeout=True,
                code="GENERATION_TIMEOUT"
            )
        except (httpx.ConnectError, httpx.NetworkError) as e:
            latency_ms = int((time.perf_counter() - t0) * 1000)
            return ProviderResult(
                success=False,
                provider_name="gemini",
                model_identifier=self.model,
                origin="cloud_ai",
                latency_ms=latency_ms,
                http_status=503,
                error_message=f"Network error ({type(e).__name__}): Unable to reach Google servers.",
                is_offline=True,
                is_quota_error=False,
                code="NETWORK_UNAVAILABLE"
            )
        except json.JSONDecodeError as e:
            latency_ms = int((time.perf_counter() - t0) * 1000)
            logger.error("Failed to parse Gemini JSON output: %s", e)
            return ProviderResult(
                success=False,
                provider_name="gemini",
                model_identifier=self.model,
                origin="cloud_ai",
                latency_ms=latency_ms,
                http_status=502,
                error_message=f"Malformed model output: {e}",
                code="GEMINI_API_ERROR"
            )
        except Exception as e:
            latency_ms = int((time.perf_counter() - t0) * 1000)
            logger.error("Gemini invocation failed: %s", e, exc_info=False)
            return ProviderResult(
                success=False,
                provider_name="gemini",
                model_identifier=self.model,
                origin="cloud_ai",
                latency_ms=latency_ms,
                http_status=500,
                error_message=f"Gemini provider exception: {type(e).__name__}",
                is_offline=True,
                is_quota_error=False,
                code="GEMINI_API_ERROR"
            )
