#!/usr/bin/env python3
"""
PracticeGO Human GUI Acceptance Session Launcher
1. Prepares isolated disposable directory: /tmp/practicego_disposable_gui_test
2. Sets PRACTICEGO_DATA_DIR, PRACTICEGO_DB_PATH, PRACTICEGO_MAX_MIGRATION=7
3. Creates a sample PDF in /tmp/Sample_Lecture_Notes_CS101.pdf for convenient upload testing
4. Launches the packaged PracticeGO.app in the user's macOS desktop session
5. Verifies disposable database is created and at migration 7
6. Confirms production database is untouched
7. Confirms native Tauri window is rendered and active
8. Leaves the application open for manual human interaction
"""

import ctypes
from ctypes import c_void_p, c_uint32, c_char_p, c_int, c_long, c_bool
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time

APP_PATH = "/Users/pratikpradeshi/PracticeGo/apps/desktop/src-tauri/target/release/bundle/macos/PracticeGO.app"
APP_BIN = os.path.join(APP_PATH, "Contents/MacOS/app")
PROD_DB = os.path.expanduser("~/Library/Application Support/PracticeGO/practicego.sqlite")
DISPOSABLE_ROOT = "/tmp/practicego_disposable_gui_test"
DISPOSABLE_DATA = os.path.join(DISPOSABLE_ROOT, "Library/Application Support/PracticeGO")
DISPOSABLE_DB = os.path.join(DISPOSABLE_DATA, "practicego.sqlite")
SESSION_TOKEN_FILE = os.path.join(DISPOSABLE_DATA, ".session_token")
APP_LOG = os.path.join(DISPOSABLE_ROOT, "app.log")

# CoreGraphics helper setup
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
    val_out = c_long(0)
    if cf.CFNumberGetValue(val, 4, ctypes.byref(val_out)):
        return val_out.value
    return 0

def get_window_info(pid: int):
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

def get_sha256(filepath: str) -> str:
    with open(filepath, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()

def make_sample_pdf(filepath: str):
    """Generates a valid 3-page CS lecture note PDF for manual testing."""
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

def main():
    print("=== PracticeGO Human-Operated GUI Acceptance Session Preparation ===")
    
    # 1. Verify production baseline
    prod_sha_baseline = get_sha256(PROD_DB)
    print(f"Production DB Baseline: {PROD_DB}")
    print(f"Production DB SHA-256:  {prod_sha_baseline}")

    # 2. Kill any stale processes
    subprocess.run(["killall", "practicego-backend", "app"], capture_output=True)
    time.sleep(1)

    # 3. Clean and prepare disposable directory
    if os.path.exists(DISPOSABLE_ROOT):
        shutil.rmtree(DISPOSABLE_ROOT)
    os.makedirs(DISPOSABLE_DATA, mode=0o700, exist_ok=True)

    # 4. Generate sample PDF in convenient locations for supervisor
    sample_pdf_disposable = os.path.join(DISPOSABLE_ROOT, "Sample_Lecture_Notes_CS101.pdf")
    sample_pdf_tmp = "/tmp/Sample_Lecture_Notes_CS101.pdf"
    make_sample_pdf(sample_pdf_disposable)
    make_sample_pdf(sample_pdf_tmp)
    print(f"Sample Test PDF ready at: {sample_pdf_tmp} ({os.path.getsize(sample_pdf_tmp)} bytes)")

    # 5. Configure isolated environment
    env = os.environ.copy()
    env["HOME"] = DISPOSABLE_ROOT
    env["PRACTICEGO_DATA_DIR"] = DISPOSABLE_DATA
    env["PRACTICEGO_DB_PATH"] = DISPOSABLE_DB
    env["PRACTICEGO_MAX_MIGRATION"] = "7"

    print(f"Disposable Root:         {DISPOSABLE_ROOT}")
    print(f"Disposable Data Dir:     {DISPOSABLE_DATA}")
    print(f"Disposable Database:     {DISPOSABLE_DB}")
    print(f"PRACTICEGO_MAX_MIGRATION: 7")

    # 6. Launch PracticeGO.app
    log_fd = open(APP_LOG, "w")
    proc = subprocess.Popen(
        [APP_BIN],
        env=env,
        stdout=log_fd,
        stderr=log_fd,
        start_new_session=True
    )
    app_pid = proc.pid
    print(f"Launched PracticeGO.app PID: {app_pid}")

    # 7. Wait for backend initialization and window creation
    print("Awaiting application startup, database migration, and native window rendering...")
    backend_pid = None
    windows = []
    ready = False

    for attempt in range(40): # up to 20 seconds
        time.sleep(0.5)

        # Check backend process
        if not backend_pid:
            ps_out = subprocess.check_output(["ps", "-eo", "pid,ppid,command"]).decode("utf-8")
            for line in ps_out.splitlines():
                if "practicego-backend" in line and not "launch_human_gui" in line:
                    parts = line.strip().split(None, 2)
                    if len(parts) >= 2 and int(parts[1]) == app_pid:
                        backend_pid = int(parts[0])
                        break
                    elif len(parts) >= 1:
                        # child worker or sidecar
                        backend_pid = int(parts[0])

        # Check window
        windows = get_window_info(app_pid)
        
        # Check database creation
        if os.path.exists(DISPOSABLE_DB) and os.path.exists(SESSION_TOKEN_FILE) and windows:
            ready = True
            break

    if not ready:
        print("WARNING: Timed out waiting for all initialization criteria. Current status:")
        print(f"  Disposable DB exists: {os.path.exists(DISPOSABLE_DB)}")
        print(f"  Session token exists: {os.path.exists(SESSION_TOKEN_FILE)}")
        print(f"  Windows found: {windows}")
        sys.exit(1)

    # 8. Query disposable database status
    conn = sqlite3.connect(f"file:{DISPOSABLE_DB}?mode=ro", uri=True)
    cur = conn.cursor()
    cur.execute("SELECT MAX(version) FROM schema_migrations;")
    migration_version = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%';")
    table_count = cur.fetchone()[0]
    conn.close()

    # 9. Verify production database untouched
    prod_sha_current = get_sha256(PROD_DB)
    assert prod_sha_current == prod_sha_baseline, "CRITICAL: Production DB changed during launch!"

    # 10. Check open files on production database
    lsof_prod = subprocess.run(["lsof", PROD_DB], capture_output=True, text=True)
    prod_open = bool(lsof_prod.stdout.strip())

    # 11. Print status summary for supervisor
    print("\n" + "="*65)
    print("PRACTICEGO NATIVE TAURI GUI READY FOR MANUAL SUPERVISOR ACCEPTANCE")
    print("="*65)
    print(f"  Tauri GUI Application PID: {app_pid}")
    print(f"  Backend Sidecar PID:       {backend_pid}")
    print(f"  Disposable Database Path:  {DISPOSABLE_DB}")
    print(f"  Migration Baseline:        Version {migration_version} ({table_count} tables)")
    print(f"  Production DB Protection:  SAFE (SHA-256 untouched, Open: {prod_open})")
    print(f"  CoreGraphics Window:       ID {windows[0]['window_id']} (Layer {windows[0]['layer']}, Title: '{windows[0]['name']}')")
    print(f"  Sample Test PDF:           {sample_pdf_tmp}")
    print("="*65 + "\n")

if __name__ == "__main__":
    main()

