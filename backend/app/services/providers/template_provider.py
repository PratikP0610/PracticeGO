import logging
import time
from typing import Any, Dict, List, Optional
from uuid import uuid4

from app.services.providers.base import AIProvider, ProviderResult

logger = logging.getLogger("practicego.providers.template")

class TemplateProvider(AIProvider):
    """
    Deterministic Local Template Generator.
    - Used when offline and no local LLM is available, or as an instant local fallback.
    - Strictly labels question origin as 'local_template'.
    - Never masquerades as an AI-generated model response.
    """

    def is_available(self) -> bool:
        return True

    def generate_questions(
        self,
        subject_id: str,
        topic_title: str,
        effective_text: str,
        difficulty: str,
        question_types: List[str],
        count: int,
        custom_instructions: Optional[str] = None
    ) -> ProviderResult:
        t0 = time.perf_counter()
        questions: List[Dict[str, Any]] = []

        # Extract first line or summary concept from effective text if present
        snippet_focus = ""
        if effective_text:
            first_line = [l.strip() for l in effective_text.splitlines() if l.strip()]
            if first_line:
                snippet_focus = first_line[0][:80]

        for i in range(count):
            q_type = question_types[i % len(question_types)]
            idx = i + 1

            if subject_id == "ips":
                q = self._create_ips_java(topic_title, difficulty, q_type, idx, snippet_focus)
            elif subject_id == "webdev":
                q = self._create_webdev_js(topic_title, difficulty, q_type, idx, snippet_focus)
            else:  # maths
                q = self._create_maths_mcq(topic_title, difficulty, idx, snippet_focus)

            questions.append(q)

        latency_ms = int((time.perf_counter() - t0) * 1000)

        return ProviderResult(
            success=True,
            questions=questions,
            provider_name="template",
            model_identifier="deterministic-curriculum-v1",
            origin="local_template",
            prompt_tokens=len(effective_text) // 4,
            completion_tokens=len(str(questions)) // 4,
            latency_ms=latency_ms,
            http_status=200
        )

    def _create_ips_java(self, topic: str, difficulty: str, q_type: str, index: int, focus: str) -> Dict[str, Any]:
        time_target = "O(N)" if difficulty != "advanced" else "O(N log N)"
        space_target = "O(1)" if difficulty == "beginner" else "O(N)"
        focus_str = f" Focus: {focus}" if focus else ""

        if q_type == "coding":
            return {
                "title": f"{topic}: Algorithmic Problem {index}",
                "problem_statement": (
                    f"Implement an efficient Java solution for **{topic}**.{focus_str}\n\n"
                    f"### Invariants:\n"
                    f"- Required Time Complexity: `{time_target}`\n"
                    f"- Auxiliary Space: `{space_target}`\n"
                    f"- Handle edge cases where input is empty or null."
                ),
                "type": "coding",
                "difficulty": difficulty,
                "starter_code": (
                    "public class Solution {\n"
                    "    public int process(int[] data) {\n"
                    "        // TODO: Implement Java solution for " + topic + "\n"
                    "        return 0;\n"
                    "    }\n"
                    "}"
                ),
                "reference_solution": (
                    "public class Solution {\n"
                    "    public int process(int[] data) {\n"
                    "        if (data == null || data.length == 0) return 0;\n"
                    "        int accumulator = 0;\n"
                    "        for (int val : data) {\n"
                    "            accumulator += val;\n"
                    "        }\n"
                    "        return accumulator;\n"
                    "    }\n"
                    "}"
                ),
                "time_complexity": time_target,
                "space_complexity": space_target,
                "hints": [
                    f"Recall the invariant structures taught in {topic}.",
                    "Beware of boundary off-by-one errors."
                ],
                "explanation": f"Standard linear-time Java processing conforming to {topic} invariants.",
                "examples": [
                    {"input": "data = [1, 2, 3, 4]", "output": "10", "explanation": "Sum of elements is 10."}
                ],
                "constraints": ["1 <= data.length <= 10^5", "-10^6 <= data[i] <= 10^6"],
                "test_cases": [
                    {"input": "[1, 2, 3, 4]", "expected_output": "10", "is_hidden": False, "sort_order": 1},
                    {"input": "[]", "expected_output": "0", "is_hidden": True, "sort_order": 2}
                ]
            }
        elif q_type == "tracing":
            return {
                "title": f"{topic}: Execution Trace {index}",
                "problem_statement": (
                    f"Trace the exact output of this Java method for **{topic}**.{focus_str}\n"
                    f"Analyze the loop state when invoked with `values = [3, 8, 1, 6]`."
                ),
                "type": "tracing",
                "difficulty": difficulty,
                "starter_code": (
                    "public class Trace {\n"
                    "    public static int traceLoop(int[] values) {\n"
                    "        int sum = 0;\n"
                    "        for (int v : values) {\n"
                    "            if (v % 2 == 0) sum += v;\n"
                    "        }\n"
                    "        return sum;\n"
                    "    }\n"
                    "}"
                ),
                "reference_solution": "// Even elements: 8, 6. Output = 14",
                "time_complexity": "O(N)",
                "space_complexity": "O(1)",
                "hints": ["Identify which elements satisfy the conditional condition `v % 2 == 0`."],
                "explanation": "Evaluates condition on elements: 8 + 6 = 14.",
                "examples": [{"input": "values = [3, 8, 1, 6]", "output": "14"}],
                "constraints": ["values is not null"],
                "test_cases": [
                    {"input": "[3, 8, 1, 6]", "expected_output": "14", "is_hidden": False, "sort_order": 1}
                ]
            }
        else:  # debugging
            return {
                "title": f"{topic}: Debugging Challenge {index}",
                "problem_statement": (
                    f"The following Java code for **{topic}** throws an `ArrayIndexOutOfBoundsException` or produces an incorrect count.\n"
                    f"Locate and correct the defect."
                ),
                "type": "debugging",
                "difficulty": difficulty,
                "starter_code": (
                    "public class BuggySolution {\n"
                    "    public int countPositive(int[] arr) {\n"
                    "        int count = 0;\n"
                    "        for (int i = 0; i <= arr.length; i++) {\n"
                    "            if (arr[i] > 0) count++;\n"
                    "        }\n"
                    "        return count;\n"
                    "    }\n"
                    "}"
                ),
                "reference_solution": (
                    "public class BuggySolution {\n"
                    "    public int countPositive(int[] arr) {\n"
                    "        int count = 0;\n"
                    "        for (int i = 0; i < arr.length; i++) {\n"
                    "            if (arr[i] > 0) count++;\n"
                    "        }\n"
                    "        return count;\n"
                    "    }\n"
                    "}"
                ),
                "time_complexity": "O(N)",
                "space_complexity": "O(1)",
                "hints": ["Examine the loop termination condition: `i <= arr.length` vs `i < arr.length`."],
                "explanation": "Fixed index boundary from `<=` to `<`.",
                "examples": [{"input": "arr = [-1, 2, 3]", "output": "2"}],
                "constraints": ["Array length >= 0"],
                "test_cases": [
                    {"input": "[-1, 2, 3]", "expected_output": "2", "is_hidden": False, "sort_order": 1}
                ]
            }

    def _create_webdev_js(self, topic: str, difficulty: str, q_type: str, index: int, focus: str) -> Dict[str, Any]:
        focus_str = f" Context: {focus}" if focus else ""
        return {
            "title": f"{topic}: Web Dev Challenge {index}",
            "problem_statement": (
                f"Write modern JavaScript (ECMAScript) code for **{topic}**.{focus_str}\n\n"
                f"The function takes an array of items and filters/transforms them according to syllabus standards."
            ),
            "type": "coding",
            "difficulty": difficulty,
            "starter_code": (
                f"/**\n * Solution for {topic}\n * @param {{Array}} items\n * @return {{Array}}\n */\n"
                "function transformData(items) {\n"
                "    // TODO: Implement JavaScript solution\n"
                "    return [];\n"
                "}"
            ),
            "reference_solution": (
                "function transformData(items) {\n"
                "    if (!Array.isArray(items)) return [];\n"
                "    return items.filter(x => x !== null && x !== undefined);\n"
                "}"
            ),
            "time_complexity": "O(N)",
            "space_complexity": "O(N)",
            "hints": ["Use Array.prototype.filter() with truthy or defined predicates."],
            "explanation": f"Idiomatic JavaScript filtering function matching {topic}.",
            "examples": [{"input": "[1, null, 2, undefined]", "output": "[1, 2]"}],
            "constraints": ["Input is an array"],
            "test_cases": [
                {"input": "[1, null, 2, undefined]", "expected_output": "[1, 2]", "is_hidden": False, "sort_order": 1},
                {"input": "[]", "expected_output": "[]", "is_hidden": True, "sort_order": 2}
            ]
        }

    def _create_maths_mcq(self, topic: str, difficulty: str, index: int, focus: str) -> Dict[str, Any]:
        focus_str = f" Based on: {focus}" if focus else ""
        return {
            "title": f"{topic}: Analytical Assessment {index}",
            "problem_statement": (
                f"Consider the formal mathematical analysis of **{topic}**.{focus_str}\n\n"
                f"Which of the following propositions correctly states its governing property?"
            ),
            "type": "mcq",
            "difficulty": difficulty,
            "correct_option_id": "A",
            "mcq_options": [
                {"id": "A", "text": f"The asymptotic growth bound is Theta(N log N) under standard recurrence invariants."},
                {"id": "B", "text": f"The lower bound is Omega(N^2) in all possible partitions."},
                {"id": "C", "text": f"The function is undefined for all discrete non-negative inputs."},
                {"id": "D", "text": f"The closed-form auxiliary space requirement grows as 2^N."}
            ],
            "explanation": (
                f"By standard algebraic and recurrence analysis for {topic}, "
                "the solution resolves to Theta(N log N) with log N depth levels, "
                "establishing proposition A as rigorously valid."
            ),
            "hints": [
                f"Review the Master Theorem recurrence cases for {topic}.",
                "Check for balanced split partitions versus degenerate trees."
            ],
            "examples": [],
            "constraints": [],
            "test_cases": []
        }

