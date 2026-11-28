import time
import threading
import logging
from typing import Optional, Dict

logger = logging.getLogger("practicego.cancellation")


class CancellationManager:
    """
    Thread-safe registry for cooperative backend generation cancellation.
    Allows students to cancel active generation requests.
    The service polls is_cancelled() before scheduling each sub-batch and
    immediately before persisting results into SQLite.
    """

    def __init__(self, ttl_seconds: float = 3600.0):
        self._lock = threading.Lock()
        self._cancelled_requests: Dict[str, float] = {}  # client_request_id -> cancelled_at
        self._active_requests: Dict[str, float] = {}     # client_request_id -> started_at
        self._ttl_seconds = ttl_seconds

    def register_request(self, client_request_id: Optional[str]) -> None:
        """Registers a client request as currently active and purges stale records."""
        if not client_request_id:
            return
        with self._lock:
            self._active_requests[client_request_id] = time.time()
            self._sweep_locked()

    def request_cancellation(self, client_request_id: str) -> bool:
        """
        Marks the specified client_request_id as cancelled.
        Subsequent checks to is_cancelled will return True.
        """
        if not client_request_id or not client_request_id.strip():
            return False
        clean_id = client_request_id.strip()
        with self._lock:
            self._cancelled_requests[clean_id] = time.time()
            logger.info("AUDIT: Cancellation requested for generation request %s", clean_id)
            self._sweep_locked()
            return True

    def is_cancelled(self, client_request_id: Optional[str]) -> bool:
        """
        Checks whether cancellation has been requested for this client_request_id.
        """
        if not client_request_id:
            return False
        clean_id = client_request_id.strip()
        with self._lock:
            return clean_id in self._cancelled_requests

    def cleanup(self, client_request_id: Optional[str]) -> None:
        """Cleans up the active request entry while leaving the cancellation tombstone."""
        if not client_request_id:
            return
        clean_id = client_request_id.strip()
        with self._lock:
            self._active_requests.pop(clean_id, None)

    def reset(self) -> None:
        """Resets all cancellation and active request registries (primarily for testing)."""
        with self._lock:
            self._cancelled_requests.clear()
            self._active_requests.clear()

    def _sweep_locked(self) -> None:
        now = time.time()
        expired_cancelled = [
            req_id for req_id, ts in self._cancelled_requests.items()
            if now - ts > self._ttl_seconds
        ]
        for req_id in expired_cancelled:
            del self._cancelled_requests[req_id]

        expired_active = [
            req_id for req_id, ts in self._active_requests.items()
            if now - ts > self._ttl_seconds
        ]
        for req_id in expired_active:
            del self._active_requests[req_id]


cancellation_manager = CancellationManager()

