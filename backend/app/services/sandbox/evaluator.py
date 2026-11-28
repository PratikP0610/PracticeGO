"""
Academic Test Case Evaluation and Scoring Engine for PracticeGO.
Enforces:
- Exact and normalized output comparison.
- Visible vs hidden test case handling.
- Fine-grained failure status distinctions (compilation, runtime, timeout, wrong answer).
- Never passes a solution merely because it compiled.
"""

import json
import re
from typing import Any, Dict, List, Optional
from app.services.sandbox.models import EvaluationReport, ExecutionStatus, TestCaseResult


class TestEvaluator:
    @classmethod
    def evaluate_results(
        cls,
        test_case_specs: List[Dict[str, Any]],
        run_results: List[Dict[str, Any]],
        compilation_error: Optional[str] = None
    ) -> EvaluationReport:
        """
        Evaluates run results against expected test case specifications.
        """
        if compilation_error:
            return EvaluationReport(
                status="compilation_error",
                is_correct=False,
                score_percent=0.0,
                passed_count=0,
                total_count=len(test_case_specs),
                total_runtime_ms=0,
                peak_memory_mb=0.0,
                test_results=[],
                compilation_error=compilation_error
            )

        test_results: List[TestCaseResult] = []
        passed_count = 0
        total_runtime_ms = 0
        peak_memory_mb = 0.0
        primary_status: ExecutionStatus = "accepted"
        first_runtime_error: Optional[str] = None

        for idx, (spec, res) in enumerate(zip(test_case_specs, run_results)):
            case_index = idx + 1
            is_hidden = bool(spec.get("is_hidden", False))
            raw_input = str(spec.get("input", ""))
            expected_out = str(spec.get("expected_output", "")).strip()

            actual_out = res.get("stdout", "").strip()
            stderr = res.get("stderr", "").strip()
            timed_out = res.get("timed_out", False)
            output_exceeded = res.get("output_limit_exceeded", False)
            returncode = res.get("returncode", 0)
            duration_ms = res.get("duration_ms", 0)
            memory_mb = res.get("memory_mb", 0.0)

            total_runtime_ms += duration_ms
            if memory_mb > peak_memory_mb:
                peak_memory_mb = memory_mb

            case_passed = False
            case_error = None

            if timed_out:
                case_error = "Time Limit Exceeded (> 4.0s)"
                if primary_status == "accepted":
                    primary_status = "timeout"
            elif output_exceeded:
                case_error = "Output Limit Exceeded (> 256 KB)"
                if primary_status == "accepted":
                    primary_status = "output_limit_exceeded"
            elif returncode != 0:
                case_error = stderr or f"Process exited with error code {returncode}"
                if primary_status == "accepted":
                    primary_status = "runtime_error"
                if not first_runtime_error:
                    first_runtime_error = case_error
            else:
                # Compare output
                case_passed = cls._compare_outputs(actual_out, expected_out)
                if not case_passed and primary_status == "accepted":
                    primary_status = "wrong_answer"

            if case_passed:
                passed_count += 1

            test_results.append(TestCaseResult(
                case_index=case_index,
                is_hidden=is_hidden,
                input=raw_input if not is_hidden else "[Hidden Test Input]",
                expected_output=expected_out if not is_hidden else "[Hidden Expected Output]",
                actual_output=actual_out if not is_hidden else ("[Output generated]" if case_passed else "[Output mismatch]"),
                passed=case_passed,
                runtime_ms=duration_ms,
                memory_mb=memory_mb,
                error=case_error if not is_hidden else (case_error if case_error else None)
            ))

        total_cases = len(test_case_specs)
        score_percent = round((passed_count / total_cases) * 100, 1) if total_cases > 0 else 0.0
        is_correct = (passed_count == total_cases) and (total_cases > 0)

        if is_correct:
            primary_status = "accepted"

        return EvaluationReport(
            status=primary_status,
            is_correct=is_correct,
            score_percent=score_percent,
            passed_count=passed_count,
            total_count=total_cases,
            total_runtime_ms=total_runtime_ms,
            peak_memory_mb=round(peak_memory_mb, 2),
            test_results=test_results,
            runtime_error=first_runtime_error
        )

    @classmethod
    def _compare_outputs(cls, actual: str, expected: str) -> bool:
        """
        Compares actual program output with expected output using multiple normalization tiers:
        1. Exact string match.
        2. Whitespace-trimmed match.
        3. Compact JSON array / object equivalence.
        4. Numeric equivalence (int vs float).
        """
        if actual == expected:
            return True

        if actual.strip() == expected.strip():
            return True

        # Normalized spacing (collapse consecutive whitespace)
        act_norm = re.sub(r'\s+', ' ', actual).strip()
        exp_norm = re.sub(r'\s+', ' ', expected).strip()
        if act_norm == exp_norm:
            return True

        # JSON compact comparison
        try:
            act_json = json.loads(actual)
            exp_json = json.loads(expected)
            if act_json == exp_json:
                return True
        except Exception:
            pass

        # Try parsing as numbers if both are single numeric tokens
        try:
            if float(actual.strip()) == float(expected.strip()):
                return True
        except Exception:
            pass

        return False

