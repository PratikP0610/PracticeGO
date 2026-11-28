"""
Isolated JavaScript Execution Engine for PracticeGO (Web Development Subject).
Executes student JavaScript code strictly inside the macOS Seatbelt sandbox:
- Syntax parsing check via Node.js --check.
- Restricted scope harness that wraps student functions and formats output.
- Full process-group isolation, resource limits, bounded I/O, and path sanitization.
"""

import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.services.sandbox.limits import BoundedProcessRunner, ProcessOutput
from app.services.sandbox.seatbelt import SeatbeltSandbox


class JavaScriptExecutor:
    NODE_PATH = "/opt/homebrew/bin/node" if os.path.exists("/opt/homebrew/bin/node") else (shutil.which("node") or "node")

    @classmethod
    def get_node_path(cls) -> str:
        try:
            from app.services.sandbox.runtime_detector import RuntimeDetector
            node_bin, _ = RuntimeDetector.resolve_node()
            if node_bin:
                return node_bin
        except Exception:
            pass
        return cls.NODE_PATH

    @classmethod
    def execute_javascript_solution(
        cls,
        student_code: str,
        test_inputs: List[str],
        timeout_seconds: float = 3.0
    ) -> Tuple[Optional[str], List[Dict[str, Any]]]:
        """
        Validates syntax, then executes student code against each test input inside an ephemeral workspace.
        Returns (syntax_error_str, list_of_run_results).
        """
        node_bin = cls.get_node_path()

        with tempfile.TemporaryDirectory(prefix="practicego_js_") as ws_dir:
            ws_path = Path(ws_dir).resolve()
            os.chmod(ws_path, 0o700)

            solution_file = ws_path / "solution.js"
            solution_file.write_text(student_code, encoding="utf-8")

            # 1. Syntax AST Check
            syntax_cmd = [node_bin, "--check", str(solution_file)]
            sandboxed_syntax = SeatbeltSandbox.wrap_command(syntax_cmd, ws_path)
            syntax_res = BoundedProcessRunner.run_bounded(
                sandboxed_syntax,
                cwd=str(ws_path),
                timeout=4.0
            )

            if syntax_res.returncode != 0:
                raw_err = syntax_res.stderr or syntax_res.stdout or "Syntax error"
                sanitized = cls._sanitize_diagnostics(raw_err, str(ws_path))
                return sanitized, []

            # 2. Write Execution Harness
            harness_file = ws_path / "harness.js"
            harness_code = cls._generate_harness()
            harness_file.write_text(harness_code, encoding="utf-8")

            # 3. Execute Each Test Case
            results: List[Dict[str, Any]] = []
            for inp in test_inputs:
                clean_input = inp.strip()

                run_cmd = [
                    node_bin,
                    "--max-old-space-size=128",
                    str(harness_file),
                    clean_input
                ]
                sandboxed_run = SeatbeltSandbox.wrap_command(run_cmd, ws_path)
                exec_res = BoundedProcessRunner.run_bounded(
                    sandboxed_run,
                    cwd=str(ws_path),
                    timeout=timeout_seconds
                )

                sanitized_out = exec_res.stdout.strip()
                sanitized_err = cls._sanitize_diagnostics(exec_res.stderr.strip(), str(ws_path))

                results.append({
                    "stdout": sanitized_out,
                    "stderr": sanitized_err,
                    "returncode": exec_res.returncode,
                    "duration_ms": exec_res.duration_ms,
                    "memory_mb": exec_res.memory_mb,
                    "timed_out": exec_res.timed_out,
                    "output_limit_exceeded": exec_res.output_limit_exceeded
                })

            return None, results

    @classmethod
    def _sanitize_diagnostics(cls, raw: str, ws_path: str) -> str:
        """Removes local filesystem paths from diagnostic messages."""
        cleaned = raw.replace(ws_path + "/", "")
        cleaned = cleaned.replace(ws_path, "")
        cleaned = re.sub(r'/private/tmp/practicego_[a-zA-Z0-9_]+/', '', cleaned)
        return cleaned.strip()

    @classmethod
    def _generate_harness(cls) -> str:
        return """
const fs = require('fs');

// Read student code from solution.js
const studentCode = fs.readFileSync('./solution.js', 'utf8');

// Construct isolated scope sandbox
const sandboxScope = {
    console: {
        log: function(...args) { /* suppress debug prints or forward to stderr */ },
        error: console.error,
        warn: console.warn
    },
    Math: Math,
    Date: Date,
    Array: Array,
    Object: Object,
    String: String,
    Number: Number,
    Boolean: Boolean,
    RegExp: RegExp,
    Map: Map,
    Set: Set,
    JSON: JSON,
    parseInt: parseInt,
    parseFloat: parseFloat,
    isNaN: isNaN,
    isFinite: isFinite
};

let studentFn = null;
try {
    // Evaluate student code
    const fnWrapper = new Function(
        'sandbox',
        'with (sandbox) { ' + studentCode + '\\n' +
        'return typeof transformData === "function" ? transformData : ' +
        '(typeof majorityElement === "function" ? majorityElement : ' +
        '(typeof solution === "function" ? solution : ' +
        '(typeof solve === "function" ? solve : null))); }'
    );
    studentFn = fnWrapper(sandboxScope);
} catch (e) {
    console.error('Runtime Initialization Error: ' + e.message);
    process.exit(1);
}

if (!studentFn) {
    // Fallback: look for any function defined in the code
    const funcMatch = studentCode.match(/function\\s+([A-Za-z0-9_]+)/);
    if (funcMatch) {
        const fnName = funcMatch[1];
        try {
            const getNamedFn = new Function('sandbox', 'with (sandbox) { ' + studentCode + '\\n return ' + fnName + '; }');
            studentFn = getNamedFn(sandboxScope);
        } catch (e) {}
    }
}

if (typeof studentFn !== 'function') {
    console.error('No callable JavaScript solution function found in solution.js');
    process.exit(1);
}

// Parse input argument
let rawArg = process.argv[2] || '';
if (rawArg.includes('=')) {
    rawArg = rawArg.substring(rawArg.indexOf('=') + 1).trim();
}

let parsedArg;
try {
    parsedArg = JSON.parse(rawArg);
} catch (e) {
    parsedArg = rawArg;
}

try {
    let result;
    if (Array.isArray(parsedArg) && studentFn.length > 1 && !rawArg.startsWith('[')) {
        result = studentFn(...parsedArg);
    } else {
        result = studentFn(parsedArg);
    }

    if (result === undefined) {
        console.log('undefined');
    } else if (result === null) {
        console.log('null');
    } else if (typeof result === 'object') {
        console.log(JSON.stringify(result));
    } else {
        console.log(String(result));
    }
} catch (err) {
    console.error('Runtime Execution Error: ' + err.message);
    process.exit(1);
}
"""

