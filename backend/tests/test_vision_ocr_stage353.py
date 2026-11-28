import json
import os
import stat
import subprocess
import time
from pathlib import Path
import pytest
import pypdf

from app.config import settings
from app.database.connection import Database
from app.services.vision_ocr import (
    VisionOCRService,
    OCRError,
    OCRBinaryNotFoundError,
    OCRPathTraversalError,
    OCRDocumentNotFoundError,
    OCRInvalidDocumentError,
    OCRTimeoutError,
    OCROutputLimitExceededError,
    OCRExecutionError,
    OCRParseError,
    OCRValidationError
)
from app.schemas.ocr import OCRDocumentResultSchema

@pytest.fixture
def ocr_materials_dir(tmp_path: Path) -> Path:
    """Provides an isolated materials directory for OCR testing."""
    mat_dir = tmp_path / "materials"
    mat_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(mat_dir, 0o700)
    return mat_dir

@pytest.fixture
def ocr_service(ocr_materials_dir: Path) -> VisionOCRService:
    """Provides a VisionOCRService instance pointing to the test materials directory."""
    return VisionOCRService(materials_dir=ocr_materials_dir)

def create_blank_pdf(file_path: Path, pages: int = 2) -> Path:
    """Generates a valid blank multi-page PDF."""
    writer = pypdf.PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=300, height=300)
    with open(file_path, "wb") as f:
        writer.write(f)
    return file_path

def create_executable_script(script_path: Path, content: str) -> Path:
    """Creates an executable python script to act as a mock helper."""
    script_path.write_text(f"#!/usr/bin/env python3\n{content}")
    script_path.chmod(script_path.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)
    return script_path

# ============================================================================
# 1. Normal Text-Based & Blank PDF Tests
# ============================================================================

def test_blank_pages_document_handling(ocr_service: VisionOCRService, ocr_materials_dir: Path):
    """Verifies that a blank document produces no_text pages in exact sequential order."""
    pdf_file = ocr_materials_dir / "blank_test.pdf"
    create_blank_pdf(pdf_file, pages=3)

    res = ocr_service.recognize_document(pdf_file)
    assert isinstance(res, OCRDocumentResultSchema)
    assert res.total_pages == 3
    assert res.pages_with_text == 0
    assert res.total_lines == 0
    assert len(res.pages) == 3

    for idx, p in enumerate(res.pages, 1):
        assert p.page_number == idx
        assert p.status == "no_text"
        assert p.line_count == 0
        assert p.raw_text == ""
        assert p.lines == []
        assert p.mean_confidence == 0.0

def test_complete_tc_2_pdf_all_22_pages():
    """
    Verifies full execution across all 22 pages of TC_2.pdf.
    Confirms page ordering, line counts, non-empty text, and placeholder zero-text pages.
    """
    tc2_path = settings.resolved_materials_dir / "666e58ad4a238c169de31607f8aff7ba2540451e0216b21f8aa86460e8ef4e27_TC_2.pdf"
    if not tc2_path.exists():
        pytest.skip("TC_2.pdf not found in materials directory")

    service = VisionOCRService(materials_dir=settings.resolved_materials_dir)
    res = service.recognize_document(tc2_path, dpi=200)

    assert res.engine == "AppleVision"
    assert res.total_pages == 22
    assert res.pages_with_text == 16
    assert res.total_lines == 672
    assert res.page_level_failures == []

    # Verify complete sequential page accounting (1 to 22)
    assert [p.page_number for p in res.pages] == list(range(1, 23))

    # Verify key representative pages
    # Page 1: Printed slide
    p1 = res.pages[0]
    assert p1.status == "completed"
    assert p1.line_count == 64
    assert "Hello Learners!" in p1.raw_text
    assert "Time Complexity" in p1.raw_text

    # Page 9: Handwritten Moore's Voting Algorithm
    p9 = res.pages[8]
    assert p9.status == "completed"
    assert p9.line_count == 38
    assert "Moore's Voting Algorithm" in p9.raw_text

    # Page 11: Handwritten Pseudocode
    p11 = res.pages[10]
    assert p11.status == "completed"
    assert p11.line_count == 19
    assert "int candidate" in p11.raw_text

    # Pages 17-22: Verified blank placeholder pages
    for p_num in range(17, 23):
        p_res = res.pages[p_num - 1]
        assert p_res.status == "no_text"
        assert p_res.line_count == 0
        assert p_res.raw_text == ""

# ============================================================================
# 2. Security: Path Traversal & Symlink Escape Tests
# ============================================================================

def test_path_traversal_outside_materials_rejected(ocr_service: VisionOCRService, tmp_path: Path):
    """Verifies that attempting to read a file outside the materials directory raises OCRPathTraversalError."""
    outside_file = tmp_path / "outside.pdf"
    create_blank_pdf(outside_file)

    with pytest.raises(OCRPathTraversalError) as excinfo:
        ocr_service.recognize_document(outside_file)
    assert "authorized materials directory" in str(excinfo.value)

def test_symlink_escape_rejected(ocr_service: VisionOCRService, ocr_materials_dir: Path, tmp_path: Path):
    """Verifies that a symlink inside the materials directory pointing outside is rejected."""
    outside_target = tmp_path / "secret.pdf"
    create_blank_pdf(outside_target)

    # Symlink inside materials_dir pointing to outside_target
    symlink_path = ocr_materials_dir / "symlink_escape.pdf"
    symlink_path.symlink_to(outside_target)

    with pytest.raises(OCRPathTraversalError) as excinfo:
        ocr_service.recognize_document(symlink_path)
    assert "authorized materials directory" in str(excinfo.value)

# ============================================================================
# 3. Document Validation & Edge Cases
# ============================================================================

def test_missing_document_raises_not_found(ocr_service: VisionOCRService, ocr_materials_dir: Path):
    """Verifies that a non-existent document raises OCRDocumentNotFoundError."""
    missing_file = ocr_materials_dir / "non_existent.pdf"
    with pytest.raises(OCRDocumentNotFoundError) as excinfo:
        ocr_service.recognize_document(missing_file)
    assert "does not exist" in str(excinfo.value)

def test_empty_zero_byte_document_rejected(ocr_service: VisionOCRService, ocr_materials_dir: Path):
    """Verifies that an empty (0 byte) file is rejected prior to helper invocation."""
    empty_file = ocr_materials_dir / "empty.pdf"
    empty_file.write_bytes(b"")

    with pytest.raises(OCRInvalidDocumentError) as excinfo:
        ocr_service.recognize_document(empty_file)
    assert "0 bytes" in str(excinfo.value)

def test_corrupted_pdf_handling(ocr_service: VisionOCRService, ocr_materials_dir: Path):
    """Verifies that a corrupted, unparseable PDF raises OCRExecutionError cleanly."""
    corrupted_file = ocr_materials_dir / "corrupted.pdf"
    corrupted_file.write_bytes(b"%PDF-1.4\nGARBAGE_BYTES_NOT_A_VALID_PDF_TRAILER\n%%EOF")

    with pytest.raises(OCRExecutionError):
        ocr_service.recognize_document(corrupted_file)

# ============================================================================
# 4. Helper Failures, Timeouts & Robust Execution
# ============================================================================

def test_missing_binary_raises_error(ocr_materials_dir: Path):
    """Verifies that pointing to a non-existent binary raises OCRBinaryNotFoundError."""
    service = VisionOCRService(materials_dir=ocr_materials_dir, binary_path=Path("/tmp/non_existent_ocr_bin"))
    pdf_file = ocr_materials_dir / "test.pdf"
    create_blank_pdf(pdf_file)

    with pytest.raises(OCRBinaryNotFoundError) as excinfo:
        service.recognize_document(pdf_file)
    assert "helper binary not found" in str(excinfo.value)

def test_timeout_enforcement(ocr_materials_dir: Path, tmp_path: Path):
    """Verifies that execution timeout kills and reaps child process and raises OCRTimeoutError."""
    pdf_file = ocr_materials_dir / "timeout_test.pdf"
    create_blank_pdf(pdf_file)

    sleep_script = create_executable_script(
        tmp_path / "mock_sleep.py",
        "import time\ntime.sleep(10)\n"
    )

    service = VisionOCRService(materials_dir=ocr_materials_dir, binary_path=sleep_script)

    t0 = time.monotonic()
    with pytest.raises(OCRTimeoutError) as excinfo:
        service.recognize_document(pdf_file, timeout_seconds=0.2)
    elapsed = time.monotonic() - t0

    assert elapsed < 2.0  # Terminated quickly, didn't wait 10 seconds
    assert "timed out" in str(excinfo.value)

def test_helper_crash_handling(ocr_materials_dir: Path, tmp_path: Path):
    """Verifies that a helper crash (non-zero exit code) raises OCRExecutionError without backend crash."""
    pdf_file = ocr_materials_dir / "crash_test.pdf"
    create_blank_pdf(pdf_file)

    crash_script = create_executable_script(
        tmp_path / "mock_crash.py",
        "import sys\nsys.stderr.write('Fatal helper crash occurred\\n')\nsys.exit(1)\n"
    )

    service = VisionOCRService(materials_dir=ocr_materials_dir, binary_path=crash_script)

    with pytest.raises(OCRExecutionError) as excinfo:
        service.recognize_document(pdf_file)
    assert "Fatal helper crash occurred" in str(excinfo.value)

def test_malformed_helper_output_handling(ocr_materials_dir: Path, tmp_path: Path):
    """Verifies that malformed non-JSON helper output raises OCRParseError."""
    pdf_file = ocr_materials_dir / "malformed_test.pdf"
    create_blank_pdf(pdf_file)

    malformed_script = create_executable_script(
        tmp_path / "mock_malformed.py",
        "import sys\nsys.stdout.write('MALFORMED_OUTPUT_NOT_JSON\\n')\nsys.exit(0)\n"
    )

    service = VisionOCRService(materials_dir=ocr_materials_dir, binary_path=malformed_script)

    with pytest.raises(OCRParseError) as excinfo:
        service.recognize_document(pdf_file)
    assert "malformed" in str(excinfo.value)

# ============================================================================
# 5. Security Correction: Real-Time Bounded I/O & Process Reaping Tests
# ============================================================================

def test_oversized_stdout_terminates_helper(ocr_materials_dir: Path, tmp_path: Path):
    """
    Verifies that exceeding the stdout limit terminates and reaps the helper immediately
    and raises OCROutputLimitExceededError with sanitized error message (no path leakage).
    """
    pdf_file = ocr_materials_dir / "stdout_overflow.pdf"
    create_blank_pdf(pdf_file)

    # Mock helper that continuously generates stdout
    flood_script = create_executable_script(
        tmp_path / "mock_stdout_flood.py",
        "import sys\n"
        "for _ in range(50000):\n"
        "    sys.stdout.write('A' * 1024)\n"
        "    sys.stdout.flush()\n"
    )

    # Set a tight limit of 100 KB to verify real-time cut-off
    service = VisionOCRService(
        materials_dir=ocr_materials_dir,
        binary_path=flood_script,
        max_stdout_bytes=100 * 1024
    )

    with pytest.raises(OCROutputLimitExceededError) as excinfo:
        service.recognize_document(pdf_file)

    err_text = str(excinfo.value)
    assert "stdout" in err_text
    assert "Execution terminated" in err_text
    # Verify no filesystem paths leaked
    assert "/" not in err_text
    assert "\\" not in err_text

def test_oversized_stderr_terminates_helper(ocr_materials_dir: Path, tmp_path: Path):
    """
    Verifies that exceeding the stderr limit terminates and reaps the helper immediately
    and raises OCROutputLimitExceededError without deadlock.
    """
    pdf_file = ocr_materials_dir / "stderr_overflow.pdf"
    create_blank_pdf(pdf_file)

    flood_script = create_executable_script(
        tmp_path / "mock_stderr_flood.py",
        "import sys\n"
        "for _ in range(50000):\n"
        "    sys.stderr.write('E' * 1024)\n"
        "    sys.stderr.flush()\n"
    )

    # Set a tight limit of 50 KB
    service = VisionOCRService(
        materials_dir=ocr_materials_dir,
        binary_path=flood_script,
        max_stderr_bytes=50 * 1024
    )

    with pytest.raises(OCROutputLimitExceededError) as excinfo:
        service.recognize_document(pdf_file)

    err_text = str(excinfo.value)
    assert "stderr" in err_text
    assert "Execution terminated" in err_text
    assert "/" not in err_text

def test_no_zombie_helper_after_limit_violation(ocr_materials_dir: Path, tmp_path: Path):
    """
    Verifies that after an output limit violation or termination, the child process is
    fully reaped and leaves no zombie (<defunct>) process in the OS process table.
    """
    pdf_file = ocr_materials_dir / "zombie_test.pdf"
    create_blank_pdf(pdf_file)

    # Script records its PID to a file before flooding stdout
    pid_file = tmp_path / "child.pid"
    flood_script = create_executable_script(
        tmp_path / "mock_zombie_flood.py",
        f"import os, sys\n"
        f"with open('{pid_file}', 'w') as f:\n"
        f"    f.write(str(os.getpid()))\n"
        f"for _ in range(50000):\n"
        f"    sys.stdout.write('Z' * 1024)\n"
        f"    sys.stdout.flush()\n"
    )

    service = VisionOCRService(
        materials_dir=ocr_materials_dir,
        binary_path=flood_script,
        max_stdout_bytes=50 * 1024
    )

    with pytest.raises(OCROutputLimitExceededError):
        service.recognize_document(pdf_file)

    # Read PID written by the child
    assert pid_file.exists()
    child_pid = int(pid_file.read_text().strip())

    # Check process table with `ps -o stat,pid -p <child_pid>`
    ps_proc = subprocess.run(["ps", "-o", "stat,pid", "-p", str(child_pid)], capture_output=True, text=True)
    ps_lines = [l.strip() for l in ps_proc.stdout.strip().splitlines() if l.strip()]
    
    # If the process is completely reaped, ps outputs only the header "STAT   PID"
    # If it is a zombie, it would show "Z" in the STAT column
    zombie_lines = [l for l in ps_lines[1:] if "Z" in l]
    assert len(zombie_lines) == 0, f"Found zombie process: {zombie_lines}"

def test_backend_resilience_after_output_limit_failure(ocr_materials_dir: Path, tmp_path: Path):
    """
    Verifies that after an output limit violation, the service instance remains healthy
    and can immediately execute a normal OCR operation successfully.
    """
    pdf_fail = ocr_materials_dir / "fail_doc.pdf"
    create_blank_pdf(pdf_fail)
    pdf_valid = ocr_materials_dir / "valid_doc.pdf"
    create_blank_pdf(pdf_valid, pages=2)

    flood_script = create_executable_script(
        tmp_path / "mock_resilience_flood.py",
        "import sys\n"
        "for _ in range(50000):\n"
        "    sys.stdout.write('R' * 1024)\n"
        "    sys.stdout.flush()\n"
    )

    # 1. First run with failing binary
    failing_service = VisionOCRService(
        materials_dir=ocr_materials_dir,
        binary_path=flood_script,
        max_stdout_bytes=50 * 1024
    )
    with pytest.raises(OCROutputLimitExceededError):
        failing_service.recognize_document(pdf_fail)

    # 2. Point service back to real native binary and execute normal document
    normal_service = VisionOCRService(materials_dir=ocr_materials_dir)
    res = normal_service.recognize_document(pdf_valid)
    assert res.total_pages == 2
    assert res.engine == "AppleVision"
    assert res.total_lines == 0

# ============================================================================
# 6. Database Non-Mutation Verification
# ============================================================================

def test_ocr_leaves_database_unmutated(temp_db: Database, ocr_service: VisionOCRService, ocr_materials_dir: Path):
    """Verifies that running OCR operations produces zero database mutations."""
    conn = temp_db.get_connection()
    topics_before = conn.execute("SELECT COUNT(*) FROM topics;").fetchone()[0]
    subtopics_before = conn.execute("SELECT COUNT(*) FROM subtopics;").fetchone()[0]
    documents_before = conn.execute("SELECT COUNT(*) FROM documents;").fetchone()[0]
    attempts_before = conn.execute("SELECT COUNT(*) FROM attempts;").fetchone()[0]

    pdf_file = ocr_materials_dir / "db_safety_test.pdf"
    create_blank_pdf(pdf_file)

    # Perform OCR
    res = ocr_service.recognize_document(pdf_file)
    assert res.total_pages == 2

    topics_after = conn.execute("SELECT COUNT(*) FROM topics;").fetchone()[0]
    subtopics_after = conn.execute("SELECT COUNT(*) FROM subtopics;").fetchone()[0]
    documents_after = conn.execute("SELECT COUNT(*) FROM documents;").fetchone()[0]
    attempts_after = conn.execute("SELECT COUNT(*) FROM attempts;").fetchone()[0]

    assert topics_after == topics_before
    assert subtopics_after == subtopics_before
    assert documents_after == documents_before
    assert attempts_after == attempts_before
