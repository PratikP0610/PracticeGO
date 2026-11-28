#!/usr/bin/env python3
"""
Desktop Application Lifecycle, Shutdown and Reopen Verification for PracticeGO Phase 8 Audit.
Tests:
- Launch 1 via open -n
- Process tree discovery (GUI + backend child + worker)
- HTTP health confirmation
- Clean shutdown via SIGTERM (kill -15)
- Verification that ALL child processes terminate (ZERO ORPHANS)
- Reopen via open -n
- New PID allocation & health confirmation
- Final clean shutdown & zero orphan verification
"""

import subprocess
import time
import urllib.request
from pathlib import Path

APP_PATH = Path("/Users/pratikpradeshi/PracticeGo/apps/desktop/src-tauri/target/release/bundle/macos/PracticeGO.app")

def get_practicego_processes():
    p = subprocess.run(["ps", "aux"], capture_output=True, text=True)
    matches = []
    for line in p.stdout.splitlines():
        if "PracticeGO" in line and "grep" not in line and "python" not in line:
            parts = line.split()
            pid = int(parts[1])
            cmd = " ".join(parts[10:])
            matches.append((pid, cmd))
    return matches

def wait_for_health(timeout=20):
    start = time.time()
    while time.time() - start < timeout:
        try:
            req = urllib.request.Request("http://127.0.0.1:8000/api/v1/health")
            with urllib.request.urlopen(req, timeout=1) as resp:
                if resp.status == 200:
                    return True, time.time() - start
        except Exception:
            pass
        time.sleep(0.5)
    return False, time.time() - start

print("=================================================================")
print("  PracticeGO Desktop App Lifecycle & Clean Restart Audit         ")
print("=================================================================\n")

# Step 0: Ensure clean baseline
initial_procs = get_practicego_processes()
if initial_procs:
    print(f"Warning: Cleaning up {len(initial_procs)} pre-existing processes...")
    for pid, _ in initial_procs:
        subprocess.run(["kill", "-9", str(pid)], check=False)
    time.sleep(1)

# Step 1: Launch Application Run 1
print("--- Step 1: Cold Launching PracticeGO.app (Run 1) ---")
subprocess.run(["open", "-n", str(APP_PATH)], check=True)

healthy, elapsed = wait_for_health(timeout=20)
assert healthy, f"Backend failed to respond healthy within 20s (elapsed: {elapsed:.2f}s)"
print(f"  Backend successfully healthy in {elapsed:.2f}s on http://127.0.0.1:8000")

procs1 = get_practicego_processes()
print(f"  Discovered {len(procs1)} active application processes:")
gui_pid_1 = None
backend_pids_1 = []
for pid, cmd in procs1:
    print(f"    [PID {pid}] {cmd[:80]}...")
    if "Contents/MacOS/app" in cmd:
        gui_pid_1 = pid
    elif "practicego-backend" in cmd:
        backend_pids_1.append(pid)

assert gui_pid_1, "Main GUI PID not detected!"
assert len(backend_pids_1) > 0, "Backend sidecar PID not detected!"
print(f"  -> GUI Main PID: {gui_pid_1} | Backend Child PIDs: {backend_pids_1}")

# Step 2: Graceful Termination Run 1
print(f"\n--- Step 2: Graceful Shutdown (SIGTERM to GUI Main PID {gui_pid_1}) ---")
subprocess.run(["kill", "-15", str(gui_pid_1)], check=True)

# Wait up to 5 seconds for full tree termination
terminated = False
for _ in range(10):
    time.sleep(0.5)
    remaining = get_practicego_processes()
    if len(remaining) == 0:
        terminated = True
        break

assert terminated, f"Orphan processes detected: {remaining}"
print(f"  Remaining active processes: {len(remaining)}")
print("  >>> Zero orphans confirmed! Process group termination reaped all child processes.\n")

# Step 3: Reopen Application Run 2
print("--- Step 3: Reopening PracticeGO.app (Run 2) ---")
subprocess.run(["open", "-n", str(APP_PATH)], check=True)

healthy2, elapsed2 = wait_for_health(timeout=20)
assert healthy2, f"Backend failed to respond healthy on reopen (elapsed: {elapsed2:.2f}s)"
print(f"  Backend successfully healthy on restart in {elapsed2:.2f}s on http://127.0.0.1:8000")

procs2 = get_practicego_processes()
print(f"  Discovered {len(procs2)} active application processes on Run 2:")
gui_pid_2 = None
backend_pids_2 = []
for pid, cmd in procs2:
    print(f"    [PID {pid}] {cmd[:80]}...")
    if "Contents/MacOS/app" in cmd:
        gui_pid_2 = pid
    elif "practicego-backend" in cmd:
        backend_pids_2.append(pid)

assert gui_pid_2 and gui_pid_2 != gui_pid_1, "Fresh GUI PID expected on reopen!"
assert len(backend_pids_2) > 0, "Fresh backend PIDs expected on reopen!"
assert set(backend_pids_1).isdisjoint(set(backend_pids_2)), "All PIDs must be fresh!"
print(f"  -> Fresh GUI Main PID: {gui_pid_2} | Fresh Backend Child PIDs: {backend_pids_2}")

# Step 4: Final Clean Shutdown Run 2
print(f"\n--- Step 4: Final Shutdown (SIGTERM to GUI Main PID {gui_pid_2}) ---")
subprocess.run(["kill", "-15", str(gui_pid_2)], check=True)

terminated2 = False
for _ in range(10):
    time.sleep(0.5)
    remaining2 = get_practicego_processes()
    if len(remaining2) == 0:
        terminated2 = True
        break

assert terminated2, f"Orphan processes detected on final shutdown: {remaining2}"
print(f"  Remaining active processes: {len(remaining2)}")
print("  >>> Final zero orphans confirmed! Complete lifecycle restart cycle verified.")

print("\n=================================================================")
print("  LIFECYCLE & RESTART VERIFICATION AUDIT: 100% PASSED            ")
print("=================================================================")

