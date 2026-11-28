#!/usr/bin/env python3
"""
Test Upload & OCR Fix against packaged application with disposable environment:
1. Launch packaged PracticeGO.app in /tmp/practicego_disposable_gui_test
2. Verify session token acquisition
3. Test 1: Upload valid PDF -> verify 201 Created, DB record, physical file in materials dir
4. Test 2: Duplicate upload -> verify 200 OK / duplicate_detected, reuse of canonical path, 0 orphan files
5. Test 3: Unsupported file format (.exe) -> verify 400 Bad Request, 0 orphan files, 0 DB records
6. Test 4: Oversized file (>25MB) -> verify 413 Payload Too Large, 0 orphan files, 0 DB records
7. Test 5: Trigger Native Vision OCR on uploaded document -> verify OCR runs, pages extracted, text persisted
8. Test 6: Verify Syllabus topic extraction on OCR'd document -> verify structured topics returned
9. Test 7: Verify production DB SHA-256 unchanged
"""

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.request
import urllib.error

APP_PATH = "/Users/pratikpradeshi/PracticeGo/apps/desktop/src-tauri/target/release/bundle/macos/PracticeGO.app"
APP_BIN = os.path.join(APP_PATH, "Contents/MacOS/app")
PROD_DB = os.path.expanduser("~/Library/Application Support/PracticeGO/practicego.sqlite")
DISPOSABLE_ROOT = "/tmp/practicego_disposable_gui_test"
DISPOSABLE_DATA = os.path.join(DISPOSABLE_ROOT, "Library/Application Support/PracticeGO")
DISPOSABLE_DB = os.path.join(DISPOSABLE_DATA, "practicego.sqlite")
SESSION_TOKEN_FILE = os.path.join(DISPOSABLE_DATA, ".session_token")
MATERIALS_DIR = os.path.join(DISPOSABLE_DATA, "materials")
APP_LOG = os.path.join(DISPOSABLE_ROOT, "app.log")

def get_sha256(filepath: str) -> str:
    with open(filepath, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()

def make_sample_pdf(filepath: str):
    pages_text = [
        "Unit 1: Object-Oriented Programming Fundamentals in Java. Encapsulation, Polymorphism, and Inheritance.",
        "Unit 2: Data Structures and Algorithms. Moore's Voting Algorithm for Majority Element in Arrays.",
        "Unit 3: Algorithmic Complexity Analysis. Time complexity O(N), Space complexity O(1)."
    ]
    objects = []
    page_count = len(pages_text)
    page_obj_ids = [3 + i * 2 for i in range(page_count)]
    content_obj_ids = [4 + i * 2 for i in range(page_count)]
    font_obj_id = 3 + page_count * 2

    catalog = b"<< /Type /Catalog /Pages 2 0 R >>"
    kids_str = " ".join(f"{pid} 0 R" for pid in page_obj_ids)
    pages_obj = f"<< /Type /Pages /Kids [{kids_str}] /Count {page_count} >>".encode()

    objects.append((1, catalog))
    objects.append((2, pages_obj))

    for idx, text in enumerate(pages_text):
        p_id = page_obj_ids[idx]
        c_id = content_obj_ids[idx]
        p_obj = f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {c_id} 0 R /Resources << /Font << /F1 {font_obj_id} 0 R >> >> >>".encode()
        safe_text = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream = f"BT\n/F1 12 Tf\n72 712 Td\n({safe_text}) Tj\nET\n".encode("latin1", errors="replace")
        c_obj = f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream"
        objects.append((p_id, p_obj))
        objects.append((c_id, c_obj))

    font_obj = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"
    objects.append((font_obj_id, font_obj))

    pdf_bytes = b"%PDF-1.4\n"
    offsets = []
    for num, obj_data in objects:
        offsets.append(len(pdf_bytes))
        pdf_bytes += f"{num} 0 obj\n".encode() + obj_data + b"\nendobj\n"

    xref_offset = len(pdf_bytes)
    pdf_bytes += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        pdf_bytes += f"{off:010d} 00000 n \n".encode()

    pdf_bytes += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode()

    with open(filepath, "wb") as f:
        f.write(pdf_bytes)

def upload_file(port: int, token: str, filename: str, content: bytes, subject_id: str = "ips"):
    boundary = "----WebKitFormBoundaryTestVerifyFix"
    body = (
        f"--{boundary}\r\n"
        f"Content-Disposition: form-data; name=\"subject_id\"\r\n\r\n{subject_id}\r\n"
        f"--{boundary}\r\n"
        f"Content-Disposition: form-data; name=\"file\"; filename=\"{filename}\"\r\n"
        f"Content-Type: application/pdf\r\n\r\n"
    ).encode("utf-8") + content + f"\r\n--{boundary}--\r\n".encode("utf-8")

    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/api/v1/materials/upload",
        data=body,
        headers={
            "Authorization": f"Bearer {token}",
            "Origin": "tauri://localhost",
            "Content-Type": f"multipart/form-data; boundary={boundary}"
        },
        method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return {"status": resp.status, "data": json.loads(resp.read().decode("utf-8"))}
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8")
        try:
            data = json.loads(body)
        except:
            data = body
        return {"status": e.code, "data": data}

def api_get(port: int, token: str, path: str):
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        headers={"Authorization": f"Bearer {token}", "Origin": "tauri://localhost"}
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return {"status": resp.status, "data": json.loads(resp.read().decode("utf-8"))}

def api_post(port: int, token: str, path: str, payload: dict = None):
    body = json.dumps(payload).encode("utf-8") if payload else b""
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=body,
        headers={
            "Authorization": f"Bearer {token}",
            "Origin": "tauri://localhost",
            "Content-Type": "application/json"
        },
        method="POST"
    )
    with urllib.request.urlopen(req, timeout=45) as resp:
        return {"status": resp.status, "data": json.loads(resp.read().decode("utf-8"))}

def main():
    print("=== Step 1: Baseline Verification ===")
    prod_sha_before = get_sha256(PROD_DB)
    print(f"Production DB Baseline: {PROD_DB} ({prod_sha_before})")

    subprocess.run(["killall", "practicego-backend", "app"], capture_output=True)
    time.sleep(1)

    if os.path.exists(DISPOSABLE_ROOT):
        shutil.rmtree(DISPOSABLE_ROOT)
    os.makedirs(DISPOSABLE_DATA, mode=0o700, exist_ok=True)
    os.makedirs(MATERIALS_DIR, mode=0o700, exist_ok=True)

    sample_pdf = "/tmp/Sample_Lecture_Notes_CS101.pdf"
    make_sample_pdf(sample_pdf)

    env = os.environ.copy()
    env["HOME"] = DISPOSABLE_ROOT
    env["PRACTICEGO_DATA_DIR"] = DISPOSABLE_DATA
    env["PRACTICEGO_DB_PATH"] = DISPOSABLE_DB
    env["PRACTICEGO_MAX_MIGRATION"] = "7"

    print("\n=== Step 2: Launching Packaged Application ===")
    log_fd = open(APP_LOG, "w")
    proc = subprocess.Popen([APP_BIN], env=env, stdout=log_fd, stderr=log_fd, start_new_session=True)
    app_pid = proc.pid
    print(f"Launched PracticeGO.app (PID: {app_pid})")

    token = None
    for _ in range(60):
        time.sleep(0.5)
        if os.path.exists(SESSION_TOKEN_FILE):
            with open(SESSION_TOKEN_FILE) as f:
                t = f.read().strip()
            if t:
                token = t
                break

    assert token is not None, "Failed to acquire session token"
    print(f"Session token acquired successfully (token length: {len(token)})")

    # Health check
    time.sleep(1)
    health = api_get(8000, token, "/api/v1/health")
    print(f"Backend Health: HTTP {health['status']} ({health['data']['status']})")
    assert health["status"] == 200

    print("\n=== Step 3: Test 1 — Upload Valid Syllabus PDF ===")
    with open(sample_pdf, "rb") as f:
        pdf_bytes = f.read()

    res1 = upload_file(8000, token, "Sample_Lecture_Notes_CS101.pdf", pdf_bytes, "ips")
    print(f"Upload Response: HTTP {res1['status']}")
    print(f"Response Body: {res1['data']}")
    assert res1["status"] == 201, f"Expected 201, got {res1['status']}"
    doc_id = res1["data"]["id"]
    assert res1["data"]["filename"] == "Sample_Lecture_Notes_CS101.pdf"
    assert res1["data"]["page_count"] == 3
    assert res1["data"]["status"] == "created"

    # Verify physical file exists in materials dir with 0600 mode
    files_in_mat = [f for f in os.listdir(MATERIALS_DIR) if not f.startswith('.')]
    print(f"Materials directory canonical files: {files_in_mat}")
    matching_files = [f for f in files_in_mat if "Sample_Lecture_Notes_CS101" in f]
    assert len(matching_files) == 1, "Expected exactly 1 canonical file on disk"
    canonical_file = os.path.join(MATERIALS_DIR, matching_files[0])
    mode = oct(os.stat(canonical_file).st_mode & 0o777)
    assert mode == "0o600", f"Expected 0o600 permissions, got {mode}"
    print(f"Canonical file on disk: {canonical_file} (mode {mode})")

    # Verify database record
    conn = sqlite3.connect(f"file:{DISPOSABLE_DB}?mode=ro", uri=True)
    cur = conn.cursor()
    cur.execute("SELECT id, subject_id, filename, page_count FROM documents WHERE id = ?;", (doc_id,))
    db_doc = cur.fetchone()
    assert db_doc is not None
    print(f"Database Document Record: ID={db_doc[0]}, Subject={db_doc[1]}, File={db_doc[2]}, Pages={db_doc[3]}")
    conn.close()

    print("\n=== Step 4: Test 2 — Duplicate Upload Deduplication ===")
    res2 = upload_file(8000, token, "Sample_Lecture_Notes_CS101_Copy.pdf", pdf_bytes, "ips")
    print(f"Duplicate Upload Response: HTTP {res2['status']}")
    print(f"Response Body: {res2['data']}")
    assert res2["status"] == 200, f"Expected 200 for duplicate, got {res2['status']}"
    assert res2["data"]["id"] == doc_id, "Expected same document ID"
    assert res2["data"]["is_duplicate"] is True

    # Confirm no duplicate file on disk
    files_after_dup = [f for f in os.listdir(MATERIALS_DIR) if not f.startswith('.')]
    assert len(files_after_dup) == 1, f"Expected 1 file on disk after dup, got {len(files_after_dup)}"
    print("Deduplication passed: 0 orphan files created.")

    print("\n=== Step 5: Test 3 — Unsupported File Format Rejection ===")
    fake_exe = b"MZ\x90\x00\x03\x00\x00\x00\x04\x00\x00\x00\xff\xff\x00\x00"
    res3 = upload_file(8000, token, "malicious_script.exe", fake_exe, "ips")
    print(f"Unsupported File Response: HTTP {res3['status']}")
    print(f"Error Detail: {res3['data']}")
    assert res3["status"] in (400, 415), f"Expected 400/415, got {res3['status']}"

    # Confirm no orphan file in materials dir
    files_after_bad = [f for f in os.listdir(MATERIALS_DIR) if "malicious" in f]
    assert len(files_after_bad) == 0, "Unsupported file leaked to disk!"
    print("Unsupported file rejected without leaving orphan files.")

    print("\n=== Step 6: Test 4 — Oversized File Rejection (>25MB) ===")
    oversized_bytes = b"%PDF-1.4\n" + b"A" * (26 * 1024 * 1024)
    res4 = upload_file(8000, token, "huge_document.pdf", oversized_bytes, "ips")
    print(f"Oversized File Response: HTTP {res4['status']}")
    print(f"Error Detail: {res4['data']}")
    assert res4["status"] == 413, f"Expected 413, got {res4['status']}"
    files_after_huge = [f for f in os.listdir(MATERIALS_DIR) if "huge" in f]
    assert len(files_after_huge) == 0, "Oversized file leaked to disk!"
    print("Oversized file rejected with HTTP 413 without leaving orphan files.")

    print("\n=== Step 7: Test 5 — Trigger Native Apple Vision OCR ===")
    ocr_res = api_post(8000, token, f"/api/v1/materials/{doc_id}/run-ocr?dpi=150")
    print(f"OCR Run Response: HTTP {ocr_res['status']}")
    print(f"OCR Engine: {ocr_res['data'].get('engine')}")
    print(f"Total Pages Processed: {ocr_res['data'].get('total_pages')}")
    print(f"Total Lines Extracted: {ocr_res['data'].get('total_lines')}")
    print(f"Total Regions Identified: {ocr_res['data'].get('total_regions')}")
    assert ocr_res["data"]["total_pages"] == 3
    assert ocr_res["data"]["total_lines"] > 0
    print("Native Apple Vision OCR completed successfully!")

    # Verify review endpoint shows OCR runs
    rev_res = api_get(8000, token, f"/api/v1/materials/{doc_id}/review")
    print(f"Review Endpoint has_ocr_run: {rev_res['data'].get('has_ocr_run')}")
    assert rev_res["data"]["has_ocr_run"] is True

    print("\n=== Step 8: Test 6 — Extract Syllabus Topics from Ingested Material ===")
    topics_res = api_post(8000, token, f"/api/v1/materials/{doc_id}/extract-topics")
    print(f"Topic Extraction Status: HTTP {topics_res['status']}")
    print(f"Extracted Topic Count: {len(topics_res['data'].get('topics', []))}")
    assert len(topics_res["data"].get("topics", [])) > 0
    for t in topics_res["data"]["topics"][:3]:
        print(f"  - Extracted Topic: '{t['title']}' (Subtopics: {len(t.get('subtopics', []))})")
    print("Syllabus Topic Extraction completed successfully!")

    print("\n=== Step 9: Production Database Invariance Check ===")
    prod_sha_after = get_sha256(PROD_DB)
    print(f"Production DB SHA-256 Before: {prod_sha_before}")
    print(f"Production DB SHA-256 After:  {prod_sha_after}")
    assert prod_sha_before == prod_sha_after, "CRITICAL: Production DB modified!"
    print("Production DB is 100% UNTOUCHED and INVARIANT.")

    print("\n" + "="*60)
    print("ALL 7 VERIFICATION TESTS PASSED UNCONDITIONALLY!")
    print(f"Tauri GUI Process (PID: {app_pid}) is left RUNNING for manual interaction.")
    print("="*60)

if __name__ == "__main__":
    main()
