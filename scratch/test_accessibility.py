#!/usr/bin/env python3
import os
import shutil
import signal
import subprocess
import time

APP_PATH = "/Users/pratikpradeshi/PracticeGo/apps/desktop/src-tauri/target/release/bundle/macos/PracticeGO.app"
APP_BIN = os.path.join(APP_PATH, "Contents/MacOS/app")

disposable_root = "/tmp/practicego_disposable_gui_test"
if os.path.exists(disposable_root):
    shutil.rmtree(disposable_root)
disposable_data = os.path.join(disposable_root, "Library/Application Support/PracticeGO")
disposable_db = os.path.join(disposable_data, "practicego.sqlite")
token_file = os.path.join(disposable_data, ".session_token")
os.makedirs(disposable_data, mode=0o700, exist_ok=True)

env = os.environ.copy()
env["HOME"] = disposable_root
env["PRACTICEGO_DATA_DIR"] = disposable_data
env["PRACTICEGO_DB_PATH"] = disposable_db
env["PRACTICEGO_MAX_MIGRATION"] = "7"

proc = subprocess.Popen([APP_BIN], env=env, preexec_fn=os.setsid)
print(f"Launched PracticeGO.app with PID {proc.pid}")

try:
    time.sleep(3)
    # Check process names in system events
    script = '''
    tell application "System Events"
        set pnames to name of every process
        return pnames
    end tell
    '''
    res = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
    print("Process names containing 'app' or 'Practice':")
    for p in res.stdout.strip().split(", "):
        if "app" in p.lower() or "practice" in p.lower():
            print(" -", p)

    # Try inspecting process
    for target in ["PracticeGO", "app"]:
        script_inspect = f'''
        tell application "System Events"
            if exists process "{target}" then
                tell process "{target}"
                    set wnames to name of every window
                    set ui_count to count of UI elements
                    return "{target} found! Windows: " & (wnames as string) & " | UI element count: " & (ui_count as string)
                end tell
            else
                return "{target} not found"
            end if
        end tell
        '''
        res_inspect = subprocess.run(["osascript", "-e", script_inspect], capture_output=True, text=True)
        print(f"Inspection for '{target}': {res_inspect.stdout.strip()} (err: {res_inspect.stderr.strip()})")

finally:
    print("Shutting down...")
    os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
    proc.wait(timeout=5)
    time.sleep(1)
    shutil.rmtree(disposable_root, ignore_errors=True)

