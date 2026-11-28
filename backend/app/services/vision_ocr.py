import json
import logging
import os
import sys
import selectors
import subprocess
import time
from pathlib import Path
from typing import Any

from app.config import settings
from app.schemas.ocr import (
    OCRDocumentResultSchema,
    OCRPageResultSchema,
    OCRLineSchema
)

logger = logging.getLogger("practicego.vision_ocr")

# ============================================================================
# Custom Typed Exceptions
# ============================================================================

class OCRError(Exception):
    """Base exception for all native OCR service failures."""
    pass

class OCRBinaryNotFoundError(OCRError):
    """Raised when the native practicego-vision binary is missing or non-executable."""
    pass

class OCRPathTraversalError(OCRError):
    """Raised when a provided path escapes the designated materials directory."""
    pass

class OCRDocumentNotFoundError(OCRError):
    """Raised when the target document does not exist."""
    pass

class OCRInvalidDocumentError(OCRError):
    """Raised when the document is empty, malformed, or unreadable."""
    pass

class OCRTimeoutError(OCRError):
    """Raised when the OCR helper execution exceeds the allotted timeout."""
    pass

class OCROutputLimitExceededError(OCRError):
    """Raised when the native helper exceeds maximum allowed stdout or stderr buffer limits."""
    pass

class OCRExecutionError(OCRError):
    """Raised when the native helper exits with a non-zero code or crashes."""
    pass

class OCRParseError(OCRError):
    """Raised when the native helper produces malformed, non-JSON output."""
    pass

class OCRValidationError(OCRError):
    """Raised when the native helper output fails schema validation."""
    pass

# ============================================================================
# Vision OCR Service Implementation (Stage 3.5.3)
# ============================================================================

class VisionOCRService:
    """
    Python service wrapper orchestrating the native Apple Vision OCR helper.
    Guarantees:
    - Argument-list execution (zero shell interpolation).
    - Strict materials directory sandboxing with symlink traversal rejection.
    - Real-time bounded streaming reader for both stdout (25 MB) and stderr (5 MB).
    - Deadlock-free asynchronous I/O multiplexing via selectors.
    - Immediate process termination and reaping on buffer overflow (zero zombies).
    - Explicit process timeouts and clean process termination.
    - Strict Pydantic validation of the returned recognition contract.
    - Error message sanitization preventing local path exposure.
    - Total backend resilience against helper crashes, memory limits, or timeouts.
    """

    MAX_STDOUT_BYTES = 25 * 1024 * 1024  # 25 MB output buffer ceiling (26,214,400 bytes)
    MAX_STDERR_BYTES = 5 * 1024 * 1024   # 5 MB error buffer ceiling (5,242,880 bytes)

    def __init__(
        self,
        materials_dir: Path | None = None,
        binary_path: Path | None = None,
        max_stdout_bytes: int = MAX_STDOUT_BYTES,
        max_stderr_bytes: int = MAX_STDERR_BYTES
    ):
        self.materials_dir = (materials_dir or settings.resolved_materials_dir).resolve()
        self.max_stdout_bytes = max_stdout_bytes
        self.max_stderr_bytes = max_stderr_bytes
        
        # Locate native binary across dev, frozen bundles, and Tauri application environments
        env_bin = os.getenv("PRACTICEGO_VISION_BIN")
        if binary_path:
            self.binary_path = Path(binary_path).resolve()
        elif env_bin and Path(env_bin).exists():
            self.binary_path = Path(env_bin).resolve()
        elif getattr(sys, "frozen", False) and (Path(sys.executable).parent / "practicego-vision").exists():
            self.binary_path = (Path(sys.executable).parent / "practicego-vision").resolve()
        elif getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS") and (Path(sys._MEIPASS) / "bin" / "practicego-vision").exists():
            self.binary_path = (Path(sys._MEIPASS) / "bin" / "practicego-vision").resolve()
        else:
            # Default to backend/bin/practicego-vision
            backend_root = Path(__file__).parent.parent.parent.resolve()
            self.binary_path = backend_root / "bin" / "practicego-vision"

    def validate_document_path(self, file_path: str | Path) -> Path:
        """
        Validates that the file path exists, is a regular file, and resides strictly
        within the authorized materials directory without symlink escaping.
        """
        raw_path = Path(file_path)
        
        # 1. Existence check
        if not raw_path.exists():
            raise OCRDocumentNotFoundError(f"Document '{raw_path.name}' does not exist.")
            
        # 2. Canonical resolution (dereference symlinks)
        try:
            canonical_path = raw_path.resolve(strict=True)
        except Exception as e:
            raise OCRInvalidDocumentError(f"Could not resolve document path: {e}")

        # 3. Path traversal & symlink escape verification
        try:
            canonical_materials = self.materials_dir.resolve(strict=True)
        except Exception:
            canonical_materials = self.materials_dir.resolve()

        if not canonical_path.is_relative_to(canonical_materials):
            logger.warning(
                "SECURITY: Path traversal or symlink escape detected! Path '%s' is not within materials dir '%s'",
                raw_path,
                self.materials_dir
            )
            raise OCRPathTraversalError("Access denied: Document must reside within the authorized materials directory.")

        # 4. Regular file & size validation
        if not canonical_path.is_file():
            raise OCRInvalidDocumentError(f"Target '{canonical_path.name}' is not a regular file.")
            
        if canonical_path.stat().st_size == 0:
            raise OCRInvalidDocumentError(f"Document '{canonical_path.name}' is empty (0 bytes).")

        return canonical_path

    def _execute_bounded_process(
        self,
        cmd: list[str],
        timeout_seconds: float,
        max_stdout: int | None = None,
        max_stderr: int | None = None
    ) -> tuple[str, str, int]:
        """
        Executes a subprocess with real-time stream monitoring.
        - Streams stdout and stderr without blocking or deadlocking.
        - Strictly bounds total consumed bytes on both streams.
        - If stdout exceeds max_stdout or stderr exceeds max_stderr:
          immediately kills and reaps the child process and raises OCROutputLimitExceededError.
        - If timeout expires:
          immediately kills and reaps the child process and raises OCRTimeoutError.
        - Ensures child process is always reaped (no zombie processes).
        """
        stdout_limit = max_stdout if max_stdout is not None else self.max_stdout_bytes
        stderr_limit = max_stderr if max_stderr is not None else self.max_stderr_bytes

        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                shell=False
            )
        except Exception as e:
            logger.error("Failed to spawn native OCR helper: %s", e, exc_info=True)
            raise OCRExecutionError(f"Failed to execute OCR helper: {e}") from e

        # Set pipes to non-blocking
        os.set_blocking(proc.stdout.fileno(), False)
        os.set_blocking(proc.stderr.fileno(), False)

        sel = selectors.DefaultSelector()
        sel.register(proc.stdout, selectors.EVENT_READ, data="stdout")
        sel.register(proc.stderr, selectors.EVENT_READ, data="stderr")

        stdout_chunks: list[bytes] = []
        stderr_chunks: list[bytes] = []
        stdout_bytes = 0
        stderr_bytes = 0
        exceeded_stream: tuple[str, int] | None = None

        deadline = time.monotonic() + timeout_seconds

        try:
            while sel.get_map():
                remaining_time = deadline - time.monotonic()
                if remaining_time <= 0:
                    proc.kill()
                    proc.wait()
                    raise OCRTimeoutError(
                        f"OCR processing timed out after {timeout_seconds:.0f} seconds."
                    )

                events = sel.select(timeout=min(0.2, max(0.01, remaining_time)))
                for key, mask in events:
                    stream_name = key.data
                    fileobj = key.fileobj
                    try:
                        chunk = fileobj.read(65536)
                    except Exception:
                        chunk = b""

                    if not chunk:
                        sel.unregister(fileobj)
                        try:
                            fileobj.close()
                        except Exception:
                            pass
                    else:
                        if stream_name == "stdout":
                            stdout_bytes += len(chunk)
                            if stdout_bytes > stdout_limit:
                                exceeded_stream = ("stdout", stdout_limit)
                                proc.kill()
                                proc.wait()
                                break
                            stdout_chunks.append(chunk)
                        else:
                            stderr_bytes += len(chunk)
                            if stderr_bytes > stderr_limit:
                                exceeded_stream = ("stderr", stderr_limit)
                                proc.kill()
                                proc.wait()
                                break
                            stderr_chunks.append(chunk)

                if exceeded_stream:
                    break

                # If child process exited and no events were received, drain any remaining bytes
                if proc.poll() is not None and not events:
                    for key in list(sel.get_map().values()):
                        s_name = key.data
                        f_obj = key.fileobj
                        try:
                            rest = f_obj.read()
                            if rest:
                                if s_name == "stdout":
                                    stdout_bytes += len(rest)
                                    if stdout_bytes > stdout_limit:
                                        exceeded_stream = ("stdout", stdout_limit)
                                        break
                                    stdout_chunks.append(rest)
                                else:
                                    stderr_bytes += len(rest)
                                    if stderr_bytes > stderr_limit:
                                        exceeded_stream = ("stderr", stderr_limit)
                                        break
                                    stderr_chunks.append(rest)
                        except Exception:
                            pass
                        sel.unregister(f_obj)
                        try:
                            f_obj.close()
                        except Exception:
                            pass
                    break
        finally:
            # Unregister any remaining selectors and close pipes
            for key in list(sel.get_map().values()):
                try:
                    sel.unregister(key.fileobj)
                    key.fileobj.close()
                except Exception:
                    pass
            sel.close()

            # Reap child process if not already reaped
            if proc.poll() is None:
                try:
                    proc.kill()
                    proc.wait()
                except Exception:
                    pass
            else:
                proc.wait()

        if exceeded_stream:
            stream_name, limit = exceeded_stream
            limit_mb = max(1, limit // (1024 * 1024))
            logger.error(
                "OCR helper exceeded maximum %s buffer limit (%d bytes / %d MB)",
                stream_name,
                limit,
                limit_mb
            )
            raise OCROutputLimitExceededError(
                f"OCR helper exceeded maximum allowed {stream_name} limit ({limit_mb} MB). Execution terminated."
            )

        raw_stdout = b"".join(stdout_chunks).decode("utf-8", errors="replace")
        raw_stderr = b"".join(stderr_chunks).decode("utf-8", errors="replace")
        return raw_stdout, raw_stderr, proc.returncode

    def recognize_document(
        self,
        file_path: str | Path,
        dpi: int = 200,
        uses_language_correction: bool = True,
        recognition_level: str = "accurate",
        timeout_seconds: float = 120.0
    ) -> OCRDocumentResultSchema:
        """
        Executes the native practicego-vision binary on the document and returns
        the validated OCR document result.
        """
        # 1. Validate binary readiness
        if not self.binary_path.exists():
            raise OCRBinaryNotFoundError(
                f"Native OCR helper binary not found. Expected at {self.binary_path.name}"
            )
        if not os.access(self.binary_path, os.X_OK):
            raise OCRBinaryNotFoundError(
                f"Native OCR helper binary '{self.binary_path.name}' is not executable."
            )

        # 2. Validate document path security
        canonical_doc = self.validate_document_path(file_path)

        # 3. Build argument list
        cmd = [
            str(self.binary_path),
            str(canonical_doc),
            "--dpi", str(dpi),
            "--language-correction", str(uses_language_correction).lower(),
            "--recognition-level", recognition_level.lower()
        ]

        logger.info(
            "Executing native OCR: binary=%s, doc=%s, dpi=%d, level=%s",
            self.binary_path.name,
            canonical_doc.name,
            dpi,
            recognition_level
        )

        # 4. Execute subprocess with argument list and bounded streams
        raw_stdout, raw_stderr, returncode = self._execute_bounded_process(
            cmd=cmd,
            timeout_seconds=timeout_seconds,
            max_stdout=self.max_stdout_bytes,
            max_stderr=self.max_stderr_bytes
        )

        # 5. Check exit code
        if returncode != 0:
            err_msg = raw_stderr.strip() or f"Process exited with code {returncode}"
            # Sanitize paths from error message
            sanitized_err = err_msg.replace(str(self.materials_dir), "[MATERIALS_DIR]")
            sanitized_err = sanitized_err.replace(str(canonical_doc.parent), "[DIR]")
            logger.error("OCR helper failed with code %d: %s", returncode, sanitized_err)
            raise OCRExecutionError(f"OCR helper failed: {sanitized_err}")

        # 6. Parse JSON stdout
        try:
            data = json.loads(raw_stdout)
        except json.JSONDecodeError as e:
            logger.error("OCR helper emitted invalid JSON: %s", e)
            raise OCRParseError("OCR helper emitted malformed non-JSON output.") from e

        # 7. Validate with Pydantic Schema
        try:
            # Snake_case conversion for raw Swift camelCase keys
            document_result = OCRDocumentResultSchema(
                engine=data.get("engine", "AppleVision"),
                engine_version=data.get("engineVersion", "1.0.0"),
                os_version=data.get("osVersion", "unknown"),
                dpi=data.get("dpi", dpi),
                uses_language_correction=data.get("usesLanguageCorrection", uses_language_correction),
                recognition_level=data.get("recognitionLevel", recognition_level),
                total_pages=data["totalPages"],
                pages_with_text=data["pagesWithText"],
                total_lines=data["totalLines"],
                total_duration_ms=data["totalDurationMs"],
                peak_rss_bytes=data["peakRssBytes"],
                page_level_failures=data.get("pageLevelFailures", []),
                pages=[
                    OCRPageResultSchema(
                        page_number=p["pageNumber"],
                        width=p["width"],
                        height=p["height"],
                        status=p["status"],
                        raw_text=p["rawText"],
                        line_count=p["lineCount"],
                        lines=[
                            OCRLineSchema(
                                line_number=l["lineNumber"],
                                text=l["text"],
                                confidence=l["confidence"],
                                bounding_box=l["boundingBox"]
                            )
                            for l in p.get("lines", [])
                        ],
                        render_time_ms=p["renderTimeMs"],
                        recognize_time_ms=p["recognizeTimeMs"],
                        total_page_time_ms=p["totalPageTimeMs"],
                        mean_confidence=p["meanConfidence"],
                        error_message=p.get("errorMessage")
                    )
                    for p in data.get("pages", [])
                ]
            )
        except Exception as e:
            logger.error("OCR output failed schema validation: %s", e, exc_info=True)
            raise OCRValidationError(f"OCR output contract validation failed: {e}") from e

        logger.info(
            "OCR completed successfully: doc=%s, pages=%d (%d with text), lines=%d, duration=%.1fms, peak_rss=%.1fMB",
            canonical_doc.name,
            document_result.total_pages,
            document_result.pages_with_text,
            document_result.total_lines,
            document_result.total_duration_ms,
            document_result.peak_rss_bytes / (1024 * 1024)
        )

        return document_result

vision_ocr_service = VisionOCRService()
