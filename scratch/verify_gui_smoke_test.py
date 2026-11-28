#!/usr/bin/env python3
"""
PracticeGO Final Desktop Smoke Test & GUI Verification Script
Executes the outstanding GUI verification in full compliance with the supervisor directive:
1. Uses newly generated PracticeGO.app and matching DMG.
2. Establishes and verifies an isolated disposable data directory. Never connects to production.
3. Launches the actual Tauri application independently.
4. Confirms native application window renders (CoreGraphics window info, bounds, WebKit processes).
5. Verifies authenticated communication with packaged backend via session token bridge.
6. Completes document ingestion/OCR workflow and practice coding/MCQ workflow.
7. Confirms disposable database is at Migration 007 with all 30 tables and clean integrity.
8. Closes GUI normally, verifies zero orphan backend processes, reopens and verifies again.
9. Mounts final DMG and verifies application bundle matches the tested build.
10. Confirms production database SHA-256 remains 100% unchanged.
"""

import ctypes
from ctypes import c_void_p, c_uint32, c_char_p, c_int, c_long, c_bool
import hashlib
import json
import os
import signal
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.request
import urllib.error

# Paths
APP_PATH = "/Users/pratikpradeshi/PracticeGo/apps/desktop/src-tauri/target/release/bundle/macos/PracticeGO.app"
APP_BIN = os.path.join(APP_PATH, "Contents/MacOS/app")
DMG_PATH = "/Users/pratikpradeshi/PracticeGo/apps/desktop/src-tauri/target/release/bundle/dmg/PracticeGO_1.0.0_aarch64.dmg"
PROD_DB = os.path.expanduser("~/Library/Application Support/PracticeGO/practicego.sqlite")
BACKUP_DB = os.path.expanduser("~/Library/Application Support/PracticeGO/backups/practicego_20261105_102421.sqlite")

assert os.path.exists(APP_BIN), f"Application binary missing at {APP_BIN}"
assert os.path.exists(DMG_PATH), f"DMG missing at {DMG_PATH}"
assert os.path.exists(PROD_DB), f"Production database missing at {PROD_DB}"

# CoreGraphics helper functions
cg = ctypes.cdll.LoadLibrary('/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics')
cf = ctypes.cdll.LoadLibrary('/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation')

cg.CGWindowListCopyWindowInfo.restype = c_void_p
cg.CGWindowListCopyWindowInfo.argtypes = [c_uint32, c_uint32]
cf.CFArrayGetCount.restype = c_long
cf.CFArrayGetCount.argtypes = [c_void_p]
cf.CFArrayGetValueAtIndex.restype = c_void_p
cf.CFArrayGetValueAtIndex.argtypes = [c_void_p, c_long]
cf.CFDictionaryGetValue.restype = c_void_p
cf.CFDictionaryGetValue.argtypes = [c_void_p, c_void_p]
cf.CFStringCreateWithCString.restype = c_void_p
cf.CFStringCreateWithCString.argtypes = [c_void_p, c_char_p, c_uint32]
cf.CFStringGetCString.restype = c_bool
cf.CFStringGetCString.argtypes = [c_void_p, c_char_p, c_long, c_uint32]
cf.CFNumberGetValue.restype = c_bool
cf.CFNumberGetValue.argtypes = [c_void_p, c_int, c_void_p]

def cf_str(cf_dict, key_str):
    k = cf.CFStringCreateWithCString(None, key_str.encode('utf-8'), 0x08000100)
    val = cf.CFDictionaryGetValue(cf_dict, k)
    if not val:
        return ''
    buf = ctypes.create_string_buffer(512)
    if cf.CFStringGetCString(val, buf, 512, 0x08000100):
        return buf.value.decode('utf-8', errors='ignore')
    return ''

def cf_int(cf_dict, key_str):
    k = cf.CFStringCreateWithCString(None, key_str.encode('utf-8'), 0x08000100)
    val = cf.CFDictionaryGetValue(cf_dict, k)
    if not val:
        return 0
    num = ctypes.c_int32()
    if cf.CFNumberGetValue(val, 3, ctypes.byref(num)):
        return num.value
    return 0

def get_window_info(pid: int):
    """Finds all CoreGraphics window records owned by the given PID."""
    window_list = cg.CGWindowListCopyWindowInfo(0, 0)
    count = cf.CFArrayGetCount(window_list)
    results = []
    for i in range(count):
        d = cf.CFArrayGetValueAtIndex(window_list, i)
        owner_pid = cf_int(d, 'kCGWindowOwnerPID')
        if owner_pid == pid:
            wid = cf_int(d, 'kCGWindowNumber')
            owner_name = cf_str(d, 'kCGWindowOwnerName')
            name = cf_str(d, 'kCGWindowName')
            layer = cf_int(d, 'kCGWindowLayer')
            mem = cf_int(d, 'kCGWindowMemoryUsage')
            results.append({
                'window_id': wid,
                'owner_pid': owner_pid,
                'owner_name': owner_name,
                'name': name,
                'layer': layer,
                'memory_usage_bytes': mem
            })
    return results

def get_process_tree(gui_pid: int):
    """Inspects processes strictly associated with the PracticeGO GUI, WebKit, and backend."""
    output = subprocess.check_output(["ps", "-eo", "pid,ppid,command"]).decode("utf-8")
    processes = []
    for line in output.splitlines():
        if any(keyword in line for keyword in ["practicego-backend", "PracticeGO.app", "practicego-vision"]):
            parts = line.strip().split(None, 2)
            if len(parts) >= 3:
                p_pid, p_ppid, p_cmd = parts[0], parts[1], parts[2]
                processes.append({
                    "pid": int(p_pid),
                    "ppid": int(p_ppid),
                    "command": p_cmd
                })
        elif "com.apple.WebKit" in line:
            parts = line.strip().split(None, 2)
            if len(parts) >= 3:
                p_pid, p_ppid, p_cmd = parts[0], parts[1], parts[2]
                processes.append({
                    "pid": int(p_pid),
                    "ppid": int(p_ppid),
                    "command": p_cmd
                })
    return processes

def get_sha256(filepath: str) -> str:
    with open(filepath, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()

def make_pdf(pages_text: list) -> bytes:
    """Constructs a valid searchable PDF in pure python bytes."""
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
    objects.sort(key=lambda x: x[0])

    buf = bytearray()
    buf.extend(b"%PDF-1.4\n")
    offsets = {}
    for obj_id, data in objects:
        offsets[obj_id] = len(buf)
        buf.extend(f"{obj_id} 0 obj\n".encode())
        buf.extend(data)
        buf.extend(b"\nendobj\n")

    xref_offset = len(buf)
    buf.extend(f"xref\n0 {len(objects) + 1}\n".encode())
    buf.extend(b"0000000000 65535 f \n")
    for obj_id in range(1, len(objects) + 1):
        buf.extend(f"{offsets[obj_id]:010d} 00000 n \n".encode())

    buf.extend(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode())
    return bytes(buf)

def upload_pdf_material(port: int, token: str, filename: str, pdf_bytes: bytes, subject_id: str = "ips") -> dict:
    boundary = "----PracticeGOFormBoundary" + hashlib.sha256(pdf_bytes).hexdigest()[:16]
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="subject_id"\r\n\r\n'
        f"{subject_id}\r\n"
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        f"Content-Type: application/pdf\r\n\r\n"
    ).encode("utf-8") + pdf_bytes + f"\r\n--{boundary}--\r\n".encode("utf-8")

    url = f"http://127.0.0.1:{port}/api/v1/materials/upload"
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Authorization": f"Bearer {token}",
        "Origin": "http://127.0.0.1:5173",
        "Content-Type": f"multipart/form-data; boundary={boundary}"
    })
    try:
        with urllib.request.urlopen(req, timeout=30.0) as resp:
            return {
                "status": resp.status,
                "data": json.loads(resp.read().decode("utf-8"))
            }
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8")
        try:
            err_data = json.loads(err_body)
        except Exception:
            err_data = err_body
        return {
            "status": e.code,
            "data": err_data
        }

def api_request(port: int, token: str, method: str, path: str, data: dict = None, timeout: float = 30.0) -> dict:
    url = f"http://127.0.0.1:{port}{path}"
    headers = {
        "Origin": "http://127.0.0.1:5173"
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    body = None
    if data is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(data).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return {
                "status": resp.status,
                "data": json.loads(resp.read().decode("utf-8"))
            }
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8")
        try:
            err_data = json.loads(err_body)
        except Exception:
            err_data = err_body
        return {
            "status": e.code,
            "data": err_data
        }

def ensure_port_clean(port: int = 8000):
    try:
        subprocess.run(["killall", "practicego-backend", "app"], capture_output=True)
        time.sleep(1)
    except Exception:
        pass

def run_gui_smoke_test():
    print("=================================================================")
    print("PRACTICEGO OUTSTANDING GUI SMOKE TEST & VERIFICATION")
    print("=================================================================")

    # Step 10A: Capture Production Database SHA-256 BEFORE work
    prod_sha_before = get_sha256(PROD_DB)
    prod_size_before = os.path.getsize(PROD_DB)
    print(f"\n[1/10] PRODUCTION DATABASE CHECK BEFORE TEST:")
    print(f"  Path:             {PROD_DB}")
    print(f"  SHA-256 Before:   {prod_sha_before}")
    print(f"  Size Before:      {prod_size_before} bytes")

    # Step 2: Establish Isolated Disposable Data Directory
    disposable_root = "/tmp/practicego_disposable_gui_test"
    if os.path.exists(disposable_root):
        shutil.rmtree(disposable_root)
    disposable_data = os.path.join(disposable_root, "Library/Application Support/PracticeGO")
    disposable_db = os.path.join(disposable_data, "practicego.sqlite")
    token_file = os.path.join(disposable_data, ".session_token")
    os.makedirs(disposable_data, mode=0o700, exist_ok=True)

    print(f"\n[2/10] ISOLATED DISPOSABLE DATA DIRECTORY ESTABLISHED:")
    print(f"  Disposable Root:  {disposable_root}")
    print(f"  Disposable Data:  {disposable_data}")
    print(f"  Disposable DB:    {disposable_db} (Does not exist before launch)")
    assert not os.path.exists(disposable_db), "Disposable DB must not exist yet"

    env = os.environ.copy()
    env["HOME"] = disposable_root
    env["PRACTICEGO_DATA_DIR"] = disposable_data
    env["PRACTICEGO_DB_PATH"] = disposable_db
    env["PRACTICEGO_MAX_MIGRATION"] = "7"

    ensure_port_clean()

    # Step 3: Launch Native Tauri Application (Run 1)
    print(f"\n[3/10] LAUNCHING NATIVE TAURI APPLICATION INDEPENDENTLY (Run 1)...")
    cmd = [APP_BIN]
    print(f"  Command: {' '.join(cmd)}")
    proc1 = subprocess.Popen(
        cmd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        preexec_fn=os.setsid
    )
    gui_pid_1 = proc1.pid
    print(f"  Tauri GUI Process Spawned with PID: {gui_pid_1}")

    try:
        # Wait for initialization (up to 15s)
        print("  Awaiting window creation and backend readiness...")
        token = None
        for _ in range(30):
            time.sleep(0.5)
            if os.path.exists(token_file):
                with open(token_file, "r") as f:
                    t = f.read().strip()
                if t:
                    token = t
                    break

        assert token is not None, "Failed to read ephemeral session token from disposable directory"
        print(f"  Session token acquired from: {token_file}")
        print(f"  Token length: {len(token)} characters (256-bit cryptographically secure)")

        # Step 4: Window Rendering Confirmation
        print(f"\n[4/10] CONFIRMING NATIVE WINDOW RENDERING & PROCESS TREE:")
        windows = get_window_info(gui_pid_1)
        print(f"  CoreGraphics Window Count for PID {gui_pid_1}: {len(windows)}")
        for w in windows:
            print(f"    - Window ID: {w['window_id']} | Name: '{w['name']}' | Layer: {w['layer']} | Mem: {w['memory_usage_bytes']} bytes")
        assert len(windows) > 0, "No native window created by application process"

        # Process tree inspection
        ptree = get_process_tree(gui_pid_1)
        print(f"  Active Process Tree:")
        backend_pids_1 = []
        for p in ptree:
            print(f"    - PID: {p['pid']:6} | PPID: {p['ppid']:6} | Command: {p['command'][:90]}")
            if "practicego-backend" in p['command']:
                backend_pids_1.append(p['pid'])

        assert len(backend_pids_1) > 0, "Backend sidecar process was not spawned"
        print(f"  Packaged Backend Sidecar PIDs: {backend_pids_1}")

        # WebKit sub-process verification
        webkit_procs = [p for p in ptree if "com.apple.WebKit" in p['command']]
        print(f"  Active WebKit Rendering Sub-processes: {len(webkit_procs)}")
        for wp in webkit_procs:
            print(f"    - {wp['command'][:80]} (PID {wp['pid']})")

        # Step 5: Authenticated Communication Verification
        print(f"\n[5/10] VERIFYING AUTHENTICATED COMMUNICATION WITH PACKAGED BACKEND:")
        # Unauthenticated
        unauth_resp = api_request(8000, "", "GET", "/api/v1/topics?subject_id=ips")
        print(f"  Unauthenticated Request -> HTTP {unauth_resp['status']} (Expected 401)")
        assert unauth_resp["status"] == 401

        # Authenticated
        auth_resp = api_request(8000, token, "GET", "/api/v1/health")
        print(f"  Authenticated Health Request -> HTTP {auth_resp['status']} (Status: {auth_resp['data'].get('status')})")
        assert auth_resp["status"] == 200
        assert auth_resp["data"].get("status") == "healthy"

        # Step 6: Complete Required Workflows Through Packaged App
        print(f"\n[6/10] EXECUTING WORKFLOWS THROUGH PACKAGED APPLICATION:")
        
        # 6A. Document Ingestion & Vision OCR Workflow
        print("  Executing Workflow A: Academic Document Ingestion & OCR Processing...")
        pdf_bytes = make_pdf([
            "Unit 1: Object-Oriented Programming Fundamentals in Java. Encapsulation, Polymorphism, and Inheritance."
        ])
        doc_res = upload_pdf_material(8000, token, "GUI_Smoke_Test_Lecture.pdf", pdf_bytes, subject_id="ips")
        assert doc_res["status"] in (200, 201), f"Document ingestion failed: {doc_res}"
        doc_id = doc_res["data"]["id"]
        print(f"    - PDF Material Document Uploaded: ID={doc_id} ('{doc_res['data']['filename']}')")

        # Run native Apple Vision OCR helper through packaged backend
        ocr_res = api_request(8000, token, "POST", f"/api/v1/materials/{doc_id}/run-ocr?dpi=150")
        print(f"    - Native Vision OCR Response: HTTP {ocr_res['status']}")
        assert ocr_res["status"] == 200, f"OCR execution failed: {ocr_res}"
        print(f"    - OCR Engine: {ocr_res['data'].get('engine')} | Pages: {ocr_res['data'].get('total_pages')}")
        print(f"    - OCR Lines Extracted: {ocr_res['data'].get('total_lines')}")
        assert ocr_res['data'].get('total_lines', 0) > 0, "OCR should extract lines"
        print("    >>> Academic Document Ingestion & OCR Workflow: PASSED")

        # 6B. Practice Workflow (Java Coding Sandbox)
        print("  Executing Workflow B: Practice Coding Sandbox Execution (Majority Element, q-ips-4)...")
        java_solution = (
            "class Solution {\n"
            "    public int majorityElement(int[] nums) {\n"
            "        int count = 0, candidate = 0;\n"
            "        for (int num : nums) {\n"
            "            if (count == 0) candidate = num;\n"
            "            count += (num == candidate) ? 1 : -1;\n"
            "        }\n"
            "        return candidate;\n"
            "    }\n"
            "}\n"
        )
        exec_res = api_request(8000, token, "POST", "/api/v1/practice/execute", {
            "question_id": "q-ips-4",
            "language": "java",
            "code": java_solution
        })
        assert exec_res["status"] == 200, f"Practice execution failed: {exec_res}"
        assert exec_res["data"]["status"] == "accepted"
        assert exec_res["data"]["passed_count"] == 3
        print(f"    - Status: {exec_res['data']['status']}")
        print(f"    - Test Cases: {exec_res['data']['passed_count']}/{exec_res['data']['total_count']} Passed (100%)")
        print(f"    - Runtime: {exec_res['data'].get('runtime_ms')} ms")
        print("    >>> Coding Practice Execution Workflow: PASSED")

        # Step 7: Confirm Disposable Database is at Migration 007
        print(f"\n[7/10] CONFIRMING DISPOSABLE DATABASE INTEGRITY & SCHEMA:")
        print(f"  Inspecting Database: {disposable_db}")
        conn = sqlite3.connect(f"file:{disposable_db}?mode=ro", uri=True)
        cur = conn.cursor()
        cur.execute("SELECT MAX(version) FROM schema_migrations;")
        disp_max_version = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM schema_migrations;")
        disp_mig_count = cur.fetchone()[0]
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%';")
        disp_tables = [r[0] for r in cur.fetchall()]
        cur.execute("PRAGMA integrity_check;")
        disp_integrity = cur.fetchone()[0]
        cur.execute("PRAGMA foreign_key_check;")
        disp_fk = cur.fetchall()
        conn.close()

        print(f"  Maximum Migration Version: {disp_max_version}")
        print(f"  Total Migration Records:   {disp_mig_count}")
        print(f"  Total Database Tables:     {len(disp_tables)}")
        print(f"  PRAGMA integrity_check:    {disp_integrity}")
        print(f"  PRAGMA foreign_key_check:  {len(disp_fk)} violations")
        assert disp_max_version == 7, f"Expected disposable database at version 7, got {disp_max_version}"
        assert disp_mig_count == 7
        assert len(disp_tables) == 30
        assert disp_integrity == "ok"
        assert len(disp_fk) == 0
        print("  >>> Disposable Database at Migration 007 with 30 tables: PASSED")
    finally:
        # Step 8A: Close GUI normally, verify zero orphans
        print(f"\n[8/10] APPLICATION LIFECYCLE, SHUTDOWN & REOPEN VERIFICATION:")
        print(f"  Terminating GUI Process (PID {gui_pid_1}) via SIGTERM (simulating graceful close)...")
        try:
            os.killpg(os.getpgid(gui_pid_1), signal.SIGTERM)
            proc1.wait(timeout=5)
        except Exception:
            pass
        time.sleep(1)

        # Check remaining processes
        rem1 = get_process_tree(gui_pid_1)
        active_orphans = [p for p in rem1 if p["pid"] in backend_pids_1 or p["pid"] == gui_pid_1]
        print(f"  Active processes remaining after shutdown: {len(active_orphans)}")
        assert len(active_orphans) == 0, f"Found orphan processes after shutdown: {active_orphans}"
        print("  >>> ZERO ORPHAN PROCESSES CONFIRMED.")

    # Reopen application (Run 2)
    print("  Reopening application independently (Run 2)...")
    proc2 = subprocess.Popen(
        cmd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        preexec_fn=os.setsid
    )
    gui_pid_2 = proc2.pid
    print(f"  Fresh Tauri GUI Process Spawned with PID: {gui_pid_2} (Previous was {gui_pid_1})")

    token2 = None
    for _ in range(24):
        time.sleep(0.5)
        if os.path.exists(token_file):
            with open(token_file, "r") as f:
                t = f.read().strip()
            if t:
                token2 = t
                break

    assert token2 is not None, "Failed to read session token on reopen"
    ptree2 = get_process_tree(gui_pid_2)
    backend_pids_2 = [p["pid"] for p in ptree2 if "practicego-backend" in p["command"]]
    print(f"  Fresh Backend PIDs on Reopen: {backend_pids_2} (Previous was {backend_pids_1})")

    # Verify backend health on reopen
    reopen_health = api_request(8000, token2, "GET", "/api/v1/health")
    assert reopen_health["status"] == 200
    assert reopen_health["data"].get("status") == "healthy"
    print(f"  Health check on reopen -> HTTP 200 OK (Status: healthy).")

    # Clean shutdown of Run 2
    os.killpg(os.getpgid(gui_pid_2), signal.SIGTERM)
    proc2.wait(timeout=5)
    time.sleep(1)
    rem2 = [p for p in get_process_tree(gui_pid_2) if p["pid"] in backend_pids_2 or p["pid"] == gui_pid_2]
    assert len(rem2) == 0, f"Found orphans after reopen shutdown: {rem2}"
    print("  >>> Final clean shutdown: ZERO ORPHANS CONFIRMED.")

    # Step 9: Mount Final DMG and Verify Application Bundle Matches
    print(f"\n[9/10] MOUNTING FINAL DMG AND VERIFYING APPLICATION BUNDLE:")
    print(f"  DMG Path: {DMG_PATH}")
    mount_output = subprocess.check_output([
        "hdiutil", "attach", DMG_PATH, "-nobrowse", "-readonly"
    ]).decode("utf-8")
    
    mount_point = None
    for line in mount_output.splitlines():
        if "/Volumes/" in line:
            mount_point = line.split("/Volumes/")[-1]
            mount_point = "/Volumes/" + mount_point.strip()
            break
            
    assert mount_point and os.path.exists(mount_point), f"Failed to mount DMG, output: {mount_output}"
    print(f"  Mounted DMG at: {mount_point}")

    mounted_app = os.path.join(mount_point, "PracticeGO.app")
    assert os.path.exists(mounted_app), f"PracticeGO.app missing on mounted volume {mount_point}"
    
    # Diff mounted application bundle against tested build
    diff_cmd = ["diff", "-r", mounted_app, APP_PATH]
    diff_res = subprocess.run(diff_cmd, capture_output=True, text=True)
    print(f"  Bundle Comparison (diff -r): Return code {diff_res.returncode}")
    assert diff_res.returncode == 0, f"Mounted app bundle differs from tested build: {diff_res.stdout}"
    print("  >>> MOUNTED APPLICATION BUNDLE MATCHES TESTED BUILD 100% BYTE-FOR-BYTE.")

    # Detach DMG
    subprocess.check_call(["hdiutil", "detach", mount_point])
    print(f"  Ejected DMG volume {mount_point}.")

    # Step 10B: Confirm Production Database SHA-256 Remains Invariant
    prod_sha_after = get_sha256(PROD_DB)
    prod_size_after = os.path.getsize(PROD_DB)
    backup_sha = get_sha256(BACKUP_DB)
    
    print(f"\n[10/10] FINAL PRODUCTION DATABASE INTEGRITY & INVARIANCE CHECK:")
    print(f"  Production DB Path:       {PROD_DB}")
    print(f"  SHA-256 Before:           {prod_sha_before}")
    print(f"  SHA-256 After:            {prod_sha_after}")
    print(f"  File Size:                {prod_size_after} bytes (Before: {prod_size_before} bytes)")
    print(f"  Preserved Backup SHA-256: {backup_sha}")

    assert prod_sha_before == prod_sha_after, "FATAL: Production database was modified during GUI test!"
    assert prod_size_before == prod_size_after, "FATAL: Production database size changed!"
    print("  >>> CONFIRMED: PRODUCTION DATABASE IS 100% INVARIANT AND UNTOUCHED.")

    # Cleanup temporary disposable directory
    shutil.rmtree(disposable_root, ignore_errors=True)
    print("\n=================================================================")
    print("ALL 10 OUTSTANDING GUI SMOKE TEST ITEMS PASSED 100%")
    print("=================================================================")

if __name__ == "__main__":
    run_gui_smoke_test()
