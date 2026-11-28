import uuid
from datetime import datetime, timezone
from typing import Any, Optional, Tuple
from app.database.connection import Database

class ApiLedgerRepository:
    """
    Repository for managing and auditing AI API usage.
    - Enforces application daily limits atomically.
    - Prevents race conditions during concurrent generation requests.
    - Tracks states: attempted, successful, failed, rejected_before_provider.
    - Never stores sensitive prompt text.
    """

    DEFAULT_APPLICATION_DAILY_LIMIT = 50

    def __init__(self, db: Database):
        self.db = db

    def get_configured_daily_limit(self) -> int:
        """Retrieves user-configured application daily limit from app_settings or default."""
        with self.db._lock:
            conn = self.db.get_connection()
            try:
                row = conn.execute("SELECT value FROM app_settings WHERE key = 'ai_daily_request_limit';").fetchone()
                if row and row[0]:
                    return int(row[0])
            except Exception as e:
                logger.warning("Could not read ai_daily_request_limit: %s", e)
            return self.DEFAULT_APPLICATION_DAILY_LIMIT

    def set_configured_daily_limit(self, limit: int) -> None:
        """Configures the application daily limit in app_settings."""
        now_iso = datetime.now(timezone.utc).isoformat()
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO app_settings (key, value, updated_at)
                VALUES ('ai_daily_request_limit', ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at;
                """,
                (str(limit), now_iso)
            )

    def check_and_reserve_quota(
        self,
        provider: str,
        model_identifier: str,
        endpoint: str = "/api/v1/questions/generate",
        batch_id: Optional[str] = None
    ) -> Tuple[bool, str, dict[str, Any]]:
        """
        Atomically checks remaining quota and reserves a slot if available.
        Prevents concurrent requests from exceeding the application daily limit.
        Returns: (allowed: bool, ledger_id: str, usage_status: dict)
        """
        today_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        now = datetime.now(timezone.utc)
        now_iso = now.isoformat()
        record_id = f"api_{now.strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:6]}"

        with self.db.immediate_transaction() as conn:
            # Determine daily limit atomically
            limit_row = conn.execute("SELECT value FROM app_settings WHERE key = 'ai_daily_request_limit';").fetchone()
            daily_limit = int(limit_row[0]) if limit_row and limit_row[0] else self.DEFAULT_APPLICATION_DAILY_LIMIT

            # Query count of requests initiated today (excluding pre-rejected requests)
            cursor = conn.execute(
                """
                SELECT COUNT(*), COALESCE(SUM(total_tokens), 0)
                FROM api_usage_ledger
                WHERE (request_timestamp LIKE ? OR request_timestamp LIKE ?)
                  AND (error_message IS NULL OR error_message NOT LIKE '%Application daily limit exceeded%');
                """,
                (f"{today_date}%", f"{today_date}T%")
            )
            row = cursor.fetchone()
            used_today = row[0] if row else 0
            tokens_today = row[1] if row else 0

            if used_today >= daily_limit:
                # Record rejected-before-provider entry
                conn.execute(
                    """
                    INSERT INTO api_usage_ledger (
                        id, provider, model_identifier, endpoint, request_timestamp,
                        response_timestamp, latency_ms, http_status, prompt_tokens,
                        completion_tokens, total_tokens, is_quota_error, error_message,
                        generation_batch_id
                    ) VALUES (?, ?, ?, ?, ?, ?, 0, 429, 0, 0, 0, 1, 'Application daily limit exceeded: rejected_before_provider', ?);
                    """,
                    (record_id, provider, model_identifier, endpoint, now_iso, now_iso, batch_id)
                )
                usage_status = {
                    "provider": provider,
                    "model": model_identifier,
                    "requests_used_today": used_today,
                    "requests_limit_daily": daily_limit,
                    "requests_remaining": 0,
                    "tokens_used_today": tokens_today,
                    "is_free_tier_enforced": True,
                    "quota_allowed": False
                }
                return False, record_id, usage_status

            # Reserve slot atomically as 'attempted' (http_status 100)
            conn.execute(
                """
                INSERT INTO api_usage_ledger (
                    id, provider, model_identifier, endpoint, request_timestamp,
                    response_timestamp, latency_ms, http_status, prompt_tokens,
                    completion_tokens, total_tokens, is_quota_error, error_message,
                    generation_batch_id
                ) VALUES (?, ?, ?, ?, ?, NULL, 0, 100, 0, 0, 0, 0, 'attempted', ?);
                """,
                (record_id, provider, model_identifier, endpoint, now_iso, batch_id)
            )

            usage_status = {
                "provider": provider,
                "model": model_identifier,
                "requests_used_today": used_today + 1,
                "requests_limit_daily": daily_limit,
                "requests_remaining": max(0, daily_limit - (used_today + 1)),
                "tokens_used_today": tokens_today,
                "is_free_tier_enforced": True,
                "quota_allowed": True
            }
            return True, record_id, usage_status

    def finalize_call(
        self,
        record_id: str,
        http_status: int,
        latency_ms: int,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        is_quota_error: bool = False,
        error_message: Optional[str] = None
    ) -> dict[str, Any]:
        """Finalizes an attempted call with final metrics and status."""
        now_iso = datetime.now(timezone.utc).isoformat()
        total_tokens = prompt_tokens + completion_tokens

        with self.db.transaction() as conn:
            conn.execute(
                """
                UPDATE api_usage_ledger
                SET response_timestamp = ?,
                    latency_ms = ?,
                    http_status = ?,
                    prompt_tokens = ?,
                    completion_tokens = ?,
                    total_tokens = ?,
                    is_quota_error = ?,
                    error_message = ?
                WHERE id = ?;
                """,
                (
                    now_iso, latency_ms, http_status, prompt_tokens,
                    completion_tokens, total_tokens, 1 if is_quota_error else 0,
                    error_message, record_id
                )
            )
        return self.get_by_id(record_id) # type: ignore

    def record_call(
        self,
        model_identifier: str,
        endpoint: str,
        latency_ms: int = 0,
        http_status: int = 200,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        is_quota_error: bool = False,
        error_message: str | None = None,
        generation_batch_id: str | None = None,
        provider: str = "gemini"
    ) -> dict[str, Any]:
        """Direct call recording method for legacy or offline ledger logs."""
        now = datetime.now(timezone.utc)
        record_id = f"api_{now.strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:6]}"
        now_iso = now.isoformat()
        total_tokens = prompt_tokens + completion_tokens

        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO api_usage_ledger (
                    id, provider, model_identifier, endpoint, request_timestamp,
                    response_timestamp, latency_ms, http_status, prompt_tokens,
                    completion_tokens, total_tokens, is_quota_error, error_message,
                    generation_batch_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    record_id, provider, model_identifier, endpoint, now_iso, now_iso,
                    latency_ms, http_status, prompt_tokens, completion_tokens,
                    total_tokens, 1 if is_quota_error else 0, error_message,
                    generation_batch_id
                )
            )
        return self.get_by_id(record_id) # type: ignore

    def get_by_id(self, record_id: str) -> dict[str, Any] | None:
        conn = self.db.get_connection()
        cursor = conn.execute("SELECT * FROM api_usage_ledger WHERE id = ?;", (record_id,))
        row = cursor.fetchone()
        return dict(row) if row else None

    def get_today_usage(self, model: str = "gemini-3.8-flash") -> dict[str, Any]:
        """Calculates requests used today against the application daily limit."""
        today_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        daily_limit = self.get_configured_daily_limit()
        conn = self.db.get_connection()
        cursor = conn.execute(
            """
            SELECT COUNT(*), COALESCE(SUM(total_tokens), 0)
            FROM api_usage_ledger
            WHERE (request_timestamp LIKE ? OR request_timestamp LIKE ?)
              AND (error_message IS NULL OR error_message NOT LIKE '%Application daily limit exceeded%');
            """,
            (f"{today_date}%", f"{today_date}T%")
        )
        row = cursor.fetchone()
        requests_used = row[0] if row else 0
        tokens_used = row[1] if row else 0
        remaining = max(0, daily_limit - requests_used)

        return {
            "model": model,
            "requests_used_today": requests_used,
            "requests_limit_daily": daily_limit,
            "requests_remaining": remaining,
            "tokens_used_today": tokens_used,
            "is_free_tier_enforced": True,
            "expenditure_inr": 0.00
        }
