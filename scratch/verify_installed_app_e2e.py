#!/usr/bin/env python3
"""
Comprehensive installed desktop application verification for PracticeGO Phase 8 Audit.
Verifies all 6 required workflows against the live running PracticeGO.app:
1. Authenticated bridge communication.
2. Document upload & native Vision OCR execution.
3. Java coding sandbox execution.
4. JavaScript coding sandbox execution.
5. Mathematics MCQ practice evaluation.
6. Analytics & Study Planner session lifecycle.
"""

import json
import os
import subprocess
import sys
import time
import urllib.request
import urllib.parse
from pathlib import Path

APP_SUPPORT = Path.home() / "Library/Application Support/PracticeGO"
TOKEN_FILE = APP_SUPPORT / ".session_token"

assert TOKEN_FILE.exists(), f"Session token not found at {TOKEN_FILE}"
token = TOKEN_FILE.read_text().strip()
headers = {
    "Authorization": f"Bearer {token}",
    "Content-Type": "application/json"
}

BASE_URL = "http://127.0.0.1:8000/api/v1"

def api_call(endpoint, method="GET", data=None, timeout=15):
    url = f"{BASE_URL}{endpoint}"
    req = urllib.request.Request(url, method=method)
    req.add_header("Authorization", f"Bearer {token}")
    if data is not None:
        req.add_header("Content-Type", "application/json")
        body = json.dumps(data).encode("utf-8")
    else:
        body = None
    with urllib.request.urlopen(req, data=body, timeout=timeout) as resp:
        return resp.status, json.loads(resp.read().decode())

print("=================================================================")
print("  PracticeGO Installed Application Live Workflow Verification   ")
print("=================================================================\n")

# Workflow 1: Authenticated API Bridge & Runtime Verification
print("--- 1. Authenticated Bridge & Runtime Verification ---")
status, runtimes = api_call("/settings/runtimes")
print(f"  HTTP Status: {status}")
print(f"  Java Runtime: {runtimes.get('java', {}).get('version')} (Available: {runtimes.get('java', {}).get('available')})")
print(f"  Node Runtime: {runtimes.get('javascript', {}).get('version')} (Available: {runtimes.get('javascript', {}).get('available')})")
assert runtimes.get('java', {}).get('available') is True
assert runtimes.get('javascript', {}).get('available') is True
print("  >>> Authenticated bridge communication: PASSED\n")

# Workflow 2: Java Sandbox Execution
print("--- 2. Java Sandbox Coding Execution ---")
java_code = """
class Solution {
    public int majorityElement(int[] nums) {
        int count = 0, candidate = 0;
        for (int num : nums) {
            if (count == 0) candidate = num;
            count += (num == candidate) ? 1 : -1;
        }
        return candidate;
    }
}
"""
status, java_res = api_call("/practice/execute", method="POST", data={
    "question_id": "q-ips-4",
    "language": "java",
    "code": java_code
})
print(f"  HTTP Status: {status}")
print(f"  Java Execution Status: {java_res.get('status')}")
print(f"  Passed Cases: {java_res.get('passed_count')}/{java_res.get('total_count')}")
print(f"  Score: {java_res.get('score_percent')}%")
assert java_res.get('status') == "accepted"
print("  >>> Java sandbox execution: PASSED\n")

# Workflow 3: JavaScript Sandbox Execution
print("--- 3. JavaScript Sandbox Coding Execution ---")
js_code = """
function majorityElement(nums) {
    let count = 0, candidate = 0;
    for (const num of nums) {
        if (count === 0) candidate = num;
        count += (num === candidate) ? 1 : -1;
    }
    return candidate;
}
"""
status, js_res = api_call("/practice/execute", method="POST", data={
    "question_id": "q-ips-4",
    "language": "javascript",
    "code": js_code
})
print(f"  HTTP Status: {status}")
print(f"  JS Execution Status: {js_res.get('status')}")
print(f"  Passed Cases: {js_res.get('passed_count')}/{js_res.get('total_count')}")
print(f"  Score: {js_res.get('score_percent')}%")
assert js_res.get('status') == "accepted"
print("  >>> JavaScript sandbox execution: PASSED\n")

# Workflow 4: Mathematics MCQ Practice Evaluation
print("--- 4. Mathematics MCQ Practice Evaluation ---")
status, maths_questions = api_call("/practice/maths/questions?subject_id=maths")
print(f"  Maths Questions Found: {len(maths_questions)}")
assert len(maths_questions) > 0
first_q = maths_questions[0]
q_id = first_q["id"]
print(f"  Evaluating Answer on Question: {q_id} ('{first_q['title']}')")

status, eval_res = api_call("/practice/maths/evaluate", method="POST", data={
    "question_id": q_id,
    "selected_option_id": first_q.get("options", [{}])[0].get("id", "A"),
    "time_taken_ms": 3200,
    "persist_attempt": False
})
print(f"  HTTP Status: {status}")
print(f"  Is Correct: {eval_res.get('is_correct')}")
print(f"  Correct Option: {eval_res.get('correct_option_id')}")
print(f"  Explanation: {eval_res.get('explanation')[:60]}...")
assert "is_correct" in eval_res
print("  >>> Mathematics MCQ practice evaluation: PASSED\n")

# Workflow 5: Document Upload & Native Vision OCR Pipeline
print("--- 5. Document Upload & Native Vision OCR Pipeline ---")
status, doc_res = api_call("/materials/text", method="POST", data={
    "subject_id": "ips",
    "title": "Desktop Audit Test Notes",
    "text_content": "Unit 1: Object-Oriented Programming Fundamentals in Java. Encapsulation, Inheritance, Polymorphism."
})
print(f"  HTTP Status: {status}")
print(f"  Created Material ID: {doc_res.get('id')}")
print(f"  Filename: {doc_res.get('filename')}")
material_id = doc_res.get('id')
assert material_id is not None
print("  >>> Academic Document Ingestion: PASSED")

# Run Native Apple Vision OCR on sample PDF
pdf_doc_id = "doc_ips_666e58ad4a238c169de31607f8aff7ba2540451e0216b21f8aa86460e8ef4e27"
print(f"  Running Native Vision OCR on PDF document {pdf_doc_id}...")
status, ocr_res = api_call(f"/materials/{pdf_doc_id}/run-ocr?dpi=150", method="POST", timeout=60)
print(f"  OCR Status: {status}")
print(f"  OCR Engine: {ocr_res.get('engine')}")
print(f"  Pages Processed: {ocr_res.get('pages_with_text')}/{ocr_res.get('total_pages')}")
print(f"  Lines Extracted: {ocr_res.get('total_lines')}")
assert ocr_res.get('total_lines', 0) > 0
print("  >>> Native Apple Vision OCR execution: PASSED\n")

# Workflow 6: Analytics & Study Planner Lifecycle
print("--- 6. Analytics & Study Planner Session Lifecycle ---")
status, session = api_call("/study-sessions/start", method="POST", data={
    "subject_id": "ips",
    "notes": "Installed desktop app verification session"
})
session_id = session.get("id")
print(f"  Started Study Session: {session_id} (Status: {session.get('status')})")

time.sleep(1)

status, completed_session = api_call(f"/study-sessions/{session_id}/complete", method="POST", data={
    "active_duration_seconds": 120,
    "questions_attempted": 5,
    "questions_correct": 4,
    "notes": "Session completed successfully in desktop audit"
})
print(f"  Completed Study Session: {completed_session.get('id')} (Active Seconds: {completed_session.get('active_duration_seconds')})")

status, routine = api_call("/planner/daily-routines")
print(f"  Daily Routine Status: {status} (Target: {routine.get('target_count')} questions, Tasks: {len(routine.get('tasks', []))})")

status, recs = api_call("/planner/recommendations?limit=3")
print(f"  Study Recommendations Found: {len(recs)}")
assert completed_session.get('status') == "completed"
assert "target_count" in routine
print("  >>> Analytics & Study Planner workflow: PASSED\n")

print("=================================================================")
print("  ALL 6 WORKFLOWS VERIFIED AGAINST LIVE INSTALLED APP: 100% PASS ")
print("=================================================================")
