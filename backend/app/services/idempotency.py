import hashlib
import json
import logging
import threading
import time
from typing import Optional, Dict, Any, List
from app.database.connection import Database, db as default_db

logger = logging.getLogger("practicego.idempotency")


class IdempotencyConflictError(Exception):
    """Raised when a generation request is currently in progress for this key (HTTP 409)."""
    pass


class IdempotencyParameterMismatchError(Exception):
    """Raised when request parameters differ from the original request for this key (HTTP 422)."""
    pass


def compute_request_fingerprint(
    subject_id: str,
    topic_ids: List[str],
    subtopic_ids: Optional[List[str]] = None,
    document_id: Optional[str] = None,
    difficulty: str = "intermediate",
    target_count: int = 5,
    custom_instructions: Optional[str] = None,
    allow_general_knowledge: bool = False,
    question_types: Optional[List[str]] = None
) -> str:
    """Computes a deterministic SHA-256 fingerprint of the generation request parameters."""
    params = {
        "subject_id": subject_id.strip().lower() if subject_id else "",
        "topic_ids": sorted(topic_ids or []),
        "subtopic_ids": sorted(subtopic_ids or []),
        "document_id": document_id.strip() if document_id else None,
        "difficulty": difficulty.strip().lower() if difficulty else "intermediate",
        "target_count": target_count,
        "custom_instructions": (custom_instructions or "").strip(),
        "allow_general_knowledge": bool(allow_general_knowledge),
        "question_types": sorted(question_types or [])
    }
    encoded = json.dumps(params, sort_keys=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class IdempotencyManager:
    """
    Manages generation request idempotency without schema migrations.
    Uses an in-memory thread-safe registry for concurrent in-progress locks,
    and the existing app_settings / question_banks tables for persistent storage.
    """

    def __init__(self, database: Optional[Database] = None):
        self.db = database or default_db
        self._lock = threading.Lock()
        # key -> {"fingerprint": str, "started_at": float}
        self._in_progress: Dict[str, Dict[str, Any]] = {}

    def check_and_start(
        self,
        idempotency_key: str,
        fingerprint: str,
        database: Optional[Database] = None
    ) -> Optional[str]:
        """
        Checks if the request is already in progress, completed, or mismatched.
        Returns:
            None if this is a new request (now marked in-progress).
            question_bank_id (str) if completed with matching fingerprint.
        Raises:
            IdempotencyConflictError (409) if currently in-progress.
            IdempotencyParameterMismatchError (422) if parameters differ.
        """
        if not idempotency_key or not idempotency_key.strip():
            return None

        clean_key = idempotency_key.strip()
        active_db = database or self.db

        with self._lock:
            # 1. In-progress concurrency check (in-memory)
            now = time.time()
            if clean_key in self._in_progress:
                entry = self._in_progress[clean_key]
                # If less than 185s old, reject concurrent invocation
                if now - entry["started_at"] < 185.0:
                    raise IdempotencyConflictError(
                        "Question generation is currently in progress for this request. Please wait."
                    )
                else:
                    # Stale lock, clear it
                    del self._in_progress[clean_key]

            # 2. Check persistence (app_settings or question_banks)
            record = self._get_persisted_record(clean_key, active_db)
            if record:
                if record.get("fingerprint") and record.get("fingerprint") != fingerprint:
                    raise IdempotencyParameterMismatchError(
                        "Idempotency key collision: request parameters differ from original request."
                    )
                return record.get("question_bank_id")

            # Mark as in-progress
            self._in_progress[clean_key] = {
                "fingerprint": fingerprint,
                "started_at": now
            }
            return None

    def mark_completed(
        self,
        idempotency_key: str,
        fingerprint: str,
        question_bank_id: str,
        database: Optional[Database] = None
    ) -> None:
        """Marks generation completed and records fingerprint and question bank ID in app_settings."""
        if not idempotency_key or not idempotency_key.strip():
            return

        clean_key = idempotency_key.strip()
        active_db = database or self.db

        with self._lock:
            self._in_progress.pop(clean_key, None)
            record_data = json.dumps({
                "fingerprint": fingerprint,
                "question_bank_id": question_bank_id,
                "status": "completed",
                "completed_at": time.time()
            })
            try:
                conn = active_db.get_connection()
                conn.execute(
                    """
                    INSERT INTO app_settings (key, value, updated_at)
                    VALUES (?, ?, CURRENT_TIMESTAMP)
                    ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = CURRENT_TIMESTAMP;
                    """,
                    (f"idempotency_{clean_key}", record_data)
                )
                conn.commit()
                logger.info("AUDIT: Recorded idempotency completion for key %s (bank=%s)", clean_key, question_bank_id)
            except Exception as e:
                logger.error("Failed persisting idempotency record for %s: %s", clean_key, e)

    def mark_failed_or_cancelled(self, idempotency_key: Optional[str]) -> None:
        """Clears in-progress lock on failure or cancellation to allow retry."""
        if not idempotency_key:
            return
        clean_key = idempotency_key.strip()
        with self._lock:
            self._in_progress.pop(clean_key, None)

    def reset(self) -> None:
        """Resets in-memory tracking (for test suites)."""
        with self._lock:
            self._in_progress.clear()

    def _get_persisted_record(self, idempotency_key: str, active_db: Database) -> Optional[Dict[str, Any]]:
        try:
            conn = active_db.get_connection()
            cur = conn.execute(
                "SELECT value FROM app_settings WHERE key = ?;",
                (f"idempotency_{idempotency_key}",)
            )
            row = cur.fetchone()
            if row and row[0]:
                return json.loads(row[0])

            # Fallback: check if question bank exists directly
            cur_bank = conn.execute(
                "SELECT id, question_count FROM question_banks WHERE id = ?;",
                (f"qb_{idempotency_key}",)
            )
            bank_row = cur_bank.fetchone()
            if bank_row and bank_row[1] > 0:
                return {
                    "fingerprint": None,
                    "question_bank_id": bank_row[0],
                    "status": "completed"
                }
        except Exception as e:
            logger.warning("Error reading idempotency record: %s", e)
        return None


idempotency_manager = IdempotencyManager()

