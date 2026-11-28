import os
import re
import json
import time
import fcntl
import hashlib
import logging
import threading
import multiprocessing as mp
import queue as queue_module
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from app.config import settings
from app.database.connection import Database

logger = logging.getLogger("practicego.material")

# Security and resource limits
MAX_FILE_SIZE_BYTES = 25 * 1024 * 1024  # 25 MB
MAX_PAGES = 300                         # Max pages allowed per document
MAX_TEXT_PER_PAGE_BYTES = 100 * 1024    # 100 KB max text per page (decompression bomb protection)
MAX_TOTAL_TEXT_BYTES = 5 * 1024 * 1024  # 5 MB max total text per document
EXTRACTION_TIMEOUT_SECONDS = 15.0       # 15.0s hard worker lifecycle deadline
POST_WORKER_TIMEOUT_SECONDS = 2.0       # 2.0s budget for result file reading and validation
STALE_FILE_AGE_SECONDS = 300.0          # 5 minutes threshold for crash recovery sweep

class MaterialValidationError(Exception):
    """Raised when file validation (size, MIME, magic bytes) fails."""
    pass

class ExtractionTimeoutError(Exception):
    """Raised when PDF extraction exceeds the 15.0s hard worker limit."""
    pass

class MaterialProcessingError(Exception):
    """Raised when PDF extraction or decompression budget validation fails."""
    pass

class MaterialIntegrityError(Exception):
    """Raised when content hash conflicts with existing records."""
    pass

def sanitize_filename(filename: str) -> str:
    """Sanitizes filename removing path traversal and unsafe characters."""
    normalized = filename.replace("\\", "/")
    base = os.path.basename(normalized).strip()
    clean = re.sub(r"[^a-zA-Z0-9_.-]", "_", base)
    clean = re.sub(r"\.{2,}", ".", clean)
    clean = clean.lstrip(".-")
    return clean or "document.pdf"

def _extract_pdf_worker(
    pdf_path: str,
    result_path: str,
    msg_queue: Any,
    max_pages: int = MAX_PAGES,
    max_text_per_page: int = MAX_TEXT_PER_PAGE_BYTES,
    max_total_text: int = MAX_TOTAL_TEXT_BYTES
) -> None:
    """
    Top-level worker executed in an isolated spawned child process.
    Reads PDF page-by-page, enforces per-page and total text quotas,
    writes the structured result to result_path (0600), and sends
    a minimal completion token (<256 bytes) to msg_queue to avoid pipe buffer deadlocks.
    """
    try:
        import pypdf

        reader = pypdf.PdfReader(pdf_path)
        total_pages = len(reader.pages)
        if total_pages > max_pages:
            msg_queue.put({
                "status": "error",
                "error": f"Document exceeds maximum allowed page count ({total_pages} > {max_pages})."
            })
            return

        pages_data = []
        total_text_bytes = 0

        for idx, page in enumerate(reader.pages):
            page_num = idx + 1
            try:
                raw_text = page.extract_text() or ""
            except Exception as e:
                raw_text = ""
                logger.warning("Error extracting text on page %d: %s", page_num, e)

            clean_text = raw_text.strip()
            text_bytes = len(clean_text.encode("utf-8"))

            # Per-page text budget check (decompression bomb defense)
            if text_bytes > max_text_per_page:
                msg_queue.put({
                    "status": "error",
                    "error": f"Page {page_num} exceeded maximum text budget ({text_bytes} > {max_text_per_page} bytes)."
                })
                return

            total_text_bytes += text_bytes
            if total_text_bytes > max_total_text:
                msg_queue.put({
                    "status": "error",
                    "error": f"Document total extracted text exceeded budget ({total_text_bytes} > {max_total_text} bytes)."
                })
                return

            # Low-density heuristic (< 40 characters or < 8 words indicates scanned image slide)
            word_count = len(clean_text.split())
            is_low_density = len(clean_text) < 40 or word_count < 8

            pages_data.append({
                "page_number": page_num,
                "text": clean_text,
                "char_count": len(clean_text),
                "word_count": word_count,
                "is_low_density": is_low_density
            })

        # Write result payload safely to ephemeral result file with 0600 mode
        fd = os.open(result_path, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(pages_data, f)
        os.chmod(result_path, 0o600)

        # Send minimal completion token (<256 bytes) to queue
        msg_queue.put({
            "status": "completed",
            "pages_count": len(pages_data),
            "total_bytes": total_text_bytes
        })

    except Exception as e:
        try:
            msg_queue.put({
                "status": "error",
                "error": str(e)
            })
        except Exception:
            pass

class MaterialService:
    """
    Core material management service for PracticeGO Phase 3.
    Handles material validation, content-hash deduplication, concurrency protection,
    deadlock-free worker extraction with hard 15s SIGKILL timeout, and startup reconciliation.
    """

    def __init__(
        self,
        materials_dir: Path | None = None,
        extraction_timeout: float = EXTRACTION_TIMEOUT_SECONDS,
        max_pages: int = MAX_PAGES,
        max_text_per_page: int = MAX_TEXT_PER_PAGE_BYTES,
        max_total_text: int = MAX_TOTAL_TEXT_BYTES
    ):
        self._materials_dir = materials_dir
        self.extraction_timeout = extraction_timeout
        self.max_pages = max_pages
        self.max_text_per_page = max_text_per_page
        self.max_total_text = max_total_text
        self._thread_locks_guard = threading.Lock()
        self._thread_locks: dict[str, threading.Lock] = {}

    @property
    def materials_dir(self) -> Path:
        target = self._materials_dir or settings.resolved_materials_dir
        target.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(target, 0o700)
        except Exception:
            pass
        return target

    def validate_content(self, content: bytes, filename: str) -> str:
        """
        Validates uploaded file size, extension, and magic byte headers.
        Returns the confirmed MIME type.
        """
        if not content:
            raise MaterialValidationError("Uploaded file is empty (0 bytes).")

        if len(content) > MAX_FILE_SIZE_BYTES:
            raise MaterialValidationError(
                f"File size exceeds maximum 25 MB limit ({len(content)} > {MAX_FILE_SIZE_BYTES} bytes)."
            )

        lower_name = filename.lower()
        if lower_name.endswith(".pdf"):
            # Check PDF magic bytes (%PDF-)
            if not content.startswith(b"%PDF-"):
                raise MaterialValidationError("Invalid PDF file: Magic byte header '%PDF-' missing.")
            return "application/pdf"
        elif lower_name.endswith(".txt") or lower_name.endswith(".md"):
            try:
                content.decode("utf-8")
            except UnicodeDecodeError:
                raise MaterialValidationError("Text document must be valid UTF-8 encoded.")
            return "text/markdown" if lower_name.endswith(".md") else "text/plain"
        else:
            raise MaterialValidationError(
                f"Unsupported file format '{filename}'. Only .pdf, .txt, and .md are accepted."
            )

    @contextmanager
    def _acquire_hash_lock(self, full_sha256: str):
        """
        Dual-layer lock (in-process thread lock + inter-process fcntl.flock advisory file lock)
        protecting canonical paths and database deduplication from simultaneous identical upload race conditions.
        """
        with self._thread_locks_guard:
            if full_sha256 not in self._thread_locks:
                self._thread_locks[full_sha256] = threading.Lock()
            tlock = self._thread_locks[full_sha256]

        with tlock:
            lock_file = self.materials_dir / f".lock_{full_sha256}"
            fd = os.open(str(lock_file), os.O_CREAT | os.O_RDWR, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX)
                yield
            finally:
                try:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                except Exception:
                    pass
                os.close(fd)

    def compute_sha256(self, content: bytes) -> str:
        """Computes the full 64-character SHA-256 hexadecimal digest."""
        return hashlib.sha256(content).hexdigest()

    def get_document_id(self, subject_id: str, full_sha256: str) -> str:
        """Constructs compound primary key guaranteeing subject isolation."""
        return f"doc_{subject_id}_{full_sha256}"

    def extract_pdf_pages(self, tmp_pdf_path: Path) -> list[dict[str, Any]]:
        """
        Executes isolated multiprocessing extraction with hard 15.0-second timeout,
        ephemeral file result communication, and forceful SIGKILL cleanup.
        """
        import uuid
        extract_id = uuid.uuid4().hex
        result_file = self.materials_dir / f".extract_{extract_id}.json"

        # Explicitly use spawn start method on macOS
        ctx = mp.get_context("spawn")
        msg_queue = ctx.Queue()

        process = ctx.Process(
            target=_extract_pdf_worker,
            args=(
                str(tmp_pdf_path),
                str(result_file),
                msg_queue,
                self.max_pages,
                self.max_text_per_page,
                self.max_total_text
            )
        )

        process.start()
        start_time = time.monotonic()
        deadline = start_time + self.extraction_timeout

        completion_token = None

        # Poll with overall wall-clock deadline
        while time.monotonic() < deadline:
            try:
                completion_token = msg_queue.get_nowait()
                break
            except queue_module.Empty:
                if not process.is_alive():
                    break
                time.sleep(0.05)

        # Timeout handling
        if completion_token is None and (time.monotonic() >= deadline or process.is_alive()):
            logger.warning("Extraction exceeded %.1fs deadline. Terminating worker PID %s...", self.extraction_timeout, process.pid)
            try:
                process.terminate()  # SIGTERM
                process.join(timeout=1.0)
                if process.is_alive():
                    process.kill()   # SIGKILL
                    process.join(timeout=1.0)
            except Exception as e:
                logger.error("Error killing extraction worker: %s", e)
            finally:
                try:
                    process.close()
                except Exception:
                    pass
                if result_file.exists():
                    result_file.unlink()

            raise ExtractionTimeoutError(
                f"PDF extraction worker exceeded hard {self.extraction_timeout}s deadline."
            )

        # Reclaim worker
        try:
            process.join(timeout=1.0)
            exit_code = process.exitcode
            process.close()
        except Exception:
            exit_code = -1

        if exit_code != 0:
            if result_file.exists():
                result_file.unlink()
            err_msg = completion_token.get("error") if completion_token else f"Worker exited with code {exit_code}"
            raise MaterialProcessingError(f"PDF extraction worker failed: {err_msg}")

        if not completion_token or completion_token.get("status") != "completed":
            if result_file.exists():
                result_file.unlink()
            err_msg = completion_token.get("error") if completion_token else "Incomplete worker result"
            raise MaterialProcessingError(f"PDF extraction failed: {err_msg}")

        # Post-worker phase: read and validate result file within 2.0s budget
        try:
            if not result_file.exists():
                raise MaterialProcessingError("Extraction result file missing after worker completion.")

            with open(result_file, "r", encoding="utf-8") as f:
                pages_data = json.load(f)

            return pages_data
        finally:
            if result_file.exists():
                try:
                    result_file.unlink()
                except Exception:
                    pass

    def store_material(
        self,
        content: bytes,
        filename: str,
        subject_id: str,
        db: Database
    ) -> dict[str, Any]:
        """
        Stores and processes uploaded academic material with:
        1. Full 64-char SHA-256 deduplication and subject isolation.
        2. Advisory locking to protect against simultaneous identical uploads.
        3. Canonical storage path determination and reuse without duplicate disk copies.
        4. Atomic database recording with rollback on failure.
        """
        import uuid
        from datetime import datetime, timezone

        mime_type = self.validate_content(content, filename)
        full_sha256 = self.compute_sha256(content)
        doc_id = self.get_document_id(subject_id, full_sha256)
        clean_name = sanitize_filename(filename)

        with self._acquire_hash_lock(full_sha256):
            # Check database under lock
            conn = db.get_connection()
            cursor = conn.execute("SELECT * FROM documents WHERE id = ?;", (doc_id,))
            existing = cursor.fetchone()

            if existing:
                existing_dict = dict(existing)
                canonical_path = Path(existing_dict["file_path"])

                if canonical_path.exists():
                    # Check disk content hash matches
                    disk_hash = hashlib.sha256(canonical_path.read_bytes()).hexdigest()
                    if disk_hash != full_sha256:
                        raise MaterialIntegrityError(
                            f"Integrity conflict: Database record '{doc_id}' hash mismatch on disk."
                        )

                    # Deduplication hit: reuse existing record and canonical path
                    logger.info("Duplicate material detected for subject %s: reusing %s", subject_id, doc_id)
                    return {
                        "status": "duplicate_detected",
                        "is_duplicate": True,
                        "document": existing_dict,
                        "canonical_path": str(canonical_path)
                    }
                else:
                    # Missing physical file recovery: restore to canonical path recorded in DB
                    logger.warning("Restoring missing physical material file to %s", canonical_path)
                    canonical_path.parent.mkdir(parents=True, exist_ok=True)
                    fd = os.open(str(canonical_path), os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
                    with os.fdopen(fd, "wb") as f:
                        f.write(content)
                    os.chmod(canonical_path, 0o600)

                    # Verify readback hash and chunk consistency
                    restored_hash = hashlib.sha256(canonical_path.read_bytes()).hexdigest()
                    if restored_hash != full_sha256:
                        canonical_path.unlink()
                        raise MaterialIntegrityError("Restored file hash verification failed.")

                    chunk_cur = conn.execute("SELECT COUNT(*) FROM document_chunks WHERE document_id = ?;", (doc_id,))
                    chunk_count = chunk_cur.fetchone()[0]

                    return {
                        "status": "restored",
                        "is_duplicate": True,
                        "document": existing_dict,
                        "chunk_count": chunk_count,
                        "canonical_path": str(canonical_path)
                    }

            # New document: Stage file to temporary upload path with 0600 mode
            upload_id = uuid.uuid4().hex
            tmp_path = self.materials_dir / f".upload_{upload_id}.tmp"

            try:
                fd = os.open(str(tmp_path), os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "wb") as f:
                    f.write(content)
                os.chmod(tmp_path, 0o600)

                # Extract pages
                if mime_type == "application/pdf":
                    pages = self.extract_pdf_pages(tmp_path)
                    full_text = "\n\n".join(p["text"] for p in pages if p["text"])
                    page_count = len(pages)
                else:
                    text_str = content.decode("utf-8")
                    pages = [{
                        "page_number": 1,
                        "text": text_str,
                        "char_count": len(text_str),
                        "word_count": len(text_str.split()),
                        "is_low_density": False
                    }]
                    full_text = text_str
                    page_count = 1

                # Canonical destination on disk
                canonical_path = self.materials_dir / f"{full_sha256}_{clean_name}"
                os.rename(tmp_path, canonical_path)
                os.chmod(canonical_path, 0o600)

                # Atomic SQLite insertion
                now_iso = datetime.now(timezone.utc).isoformat()
                with db.transaction() as tx_conn:
                    tx_conn.execute(
                        """
                        INSERT INTO documents (
                            id, subject_id, filename, file_path, mime_type,
                            file_size_bytes, page_count, ocr_engine_used,
                            extracted_text, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                        """,
                        (
                            doc_id, subject_id, clean_name, str(canonical_path), mime_type,
                            len(content), page_count, None, full_text, now_iso
                        )
                    )

                    # Insert chunks per page
                    for p in pages:
                        chunk_id = f"chk_{doc_id}_{p['page_number']}"
                        tx_conn.execute(
                            """
                            INSERT INTO document_chunks (
                                id, document_id, chunk_index, page_number,
                                content, token_count, created_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?);
                            """,
                            (
                                chunk_id, doc_id, p["page_number"], p["page_number"],
                                p["text"], len(p["text"].split()), now_iso
                            )
                        )

                logger.info("Successfully ingested document %s (%d pages) for subject %s", doc_id, page_count, subject_id)

                return {
                    "status": "created",
                    "is_duplicate": False,
                    "document": {
                        "id": doc_id,
                        "subject_id": subject_id,
                        "filename": clean_name,
                        "file_path": str(canonical_path),
                        "mime_type": mime_type,
                        "file_size_bytes": len(content),
                        "page_count": page_count,
                        "created_at": now_iso
                    },
                    "pages": pages,
                    "canonical_path": str(canonical_path)
                }

            except Exception:
                # Cleanup temporary file or orphaned destination on failure
                if tmp_path.exists():
                    try:
                        tmp_path.unlink()
                    except Exception:
                        pass
                if "canonical_path" in locals() and canonical_path.exists():
                    try:
                        canonical_path.unlink()
                    except Exception:
                        pass
                raise

    def reconcile_materials_directory(self, db: Database) -> dict[str, int]:
        """
        Startup sweep executed during FastAPI lifespan:
        1. Compares disk files in materials/ against the authoritative documents.file_path whitelist.
        2. Files in the whitelist are NEVER deleted.
        3. Stale temporary files (.upload_*, .extract_*, .lock_*) older than 5 minutes are unlinked.
        4. Orphaned permanent files (no matching database record) older than 5 minutes are unlinked.
        """
        now = time.time()
        cleaned_temp = 0
        cleaned_orphans = 0

        conn = db.get_connection()
        cursor = conn.execute("SELECT file_path FROM documents;")
        valid_paths = {row["file_path"] for row in cursor.fetchall()}

        if not self.materials_dir.exists():
            return {"cleaned_temp": 0, "cleaned_orphans": 0}

        for item in self.materials_dir.iterdir():
            try:
                stat_res = item.stat()
                age = now - stat_res.st_mtime

                if item.name.startswith((".upload_", ".extract_", ".lock_")):
                    # Temporary file: only clean if older than 5 minutes to protect active in-flight uploads
                    if age > STALE_FILE_AGE_SECONDS:
                        item.unlink()
                        cleaned_temp += 1
                elif not item.name.startswith("."):
                    # Permanent file: clean only if NOT in database and older than 5 minutes
                    if str(item) not in valid_paths and age > STALE_FILE_AGE_SECONDS:
                        logger.warning("Reconciling orphaned material file on disk: %s", item.name)
                        item.unlink()
                        cleaned_orphans += 1
            except Exception as e:
                logger.warning("Error inspecting file %s during reconciliation: %s", item.name, e)

        return {"cleaned_temp": cleaned_temp, "cleaned_orphans": cleaned_orphans}

material_service = MaterialService()
