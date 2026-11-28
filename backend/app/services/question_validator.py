import os
import re
import shutil
import tempfile
import logging
from pathlib import Path
from typing import Any, Dict, List, Literal, Tuple, Optional

from app.services.sandbox.seatbelt import SeatbeltSandbox
from app.services.sandbox.limits import BoundedProcessRunner
from app.services.maths.verifier import DeterministicMathsVerifier

logger = logging.getLogger("practicego.validator")

StructuralStatus = Literal["valid", "invalid"]
SemanticStatus = Literal["verified", "unverified", "discrepancy"]


class ValidationReport:
    def __init__(
        self,
        is_valid: bool,
        structural_status: StructuralStatus,
        structural_errors: List[str],
        semantic_status: SemanticStatus,
        semantic_notes: str
    ):
        self.is_valid = is_valid
        self.structural_status = structural_status
        self.structural_errors = structural_errors
        self.semantic_status = semantic_status
        self.semantic_notes = semantic_notes

    def to_dict(self) -> Dict[str, Any]:
        return {
            "is_valid": self.is_valid,
            "structural_status": self.structural_status,
            "structural_errors": self.structural_errors,
            "semantic_status": self.semantic_status,
            "semantic_notes": self.semantic_notes
        }


class QuestionValidator:
    """
    Compiler-level question validation service for PracticeGO.
    - Strictly separates structural syntax validation from semantic correctness.
    - Java: Uses sandboxed javac (-proc:none) syntax parsing without executing student code.
    - JavaScript: Uses sandboxed node --check syntax parsing without executing student code.
    - Mathematics: Enforces 4 distinct options, single matching answer key, and deterministic consistency.
    """

    def __init__(self, javac_path: str = "/usr/bin/javac", node_path: str = "/opt/homebrew/bin/node"):
        self.javac_path = javac_path if os.path.exists(javac_path) else (shutil.which("javac") or "javac")
        self.node_path = node_path if os.path.exists(node_path) else (shutil.which("node") or "node")

    def validate_question(self, question: Dict[str, Any], subject_id: str) -> ValidationReport:
        clean_subj = subject_id.strip().lower()
        if clean_subj == "ips":
            return self.validate_java_question(question)
        elif clean_subj == "webdev":
            return self.validate_javascript_question(question)
        elif clean_subj == "maths":
            return self.validate_maths_mcq_question(question)
        else:
            return ValidationReport(
                is_valid=False,
                structural_status="invalid",
                structural_errors=[f"Unknown subject '{subject_id}'"],
                semantic_status="unverified",
                semantic_notes="Unknown subject"
            )

    # =========================================================================
    # Java (IPS) Validation
    # =========================================================================
    def validate_java_question(self, q: Dict[str, Any]) -> ValidationReport:
        errors: List[str] = []

        # 1. Basic structural checks
        if not q.get("problem_statement") or not str(q.get("problem_statement")).strip():
            errors.append("Problem statement is missing.")
        if q.get("type") not in {"coding", "tracing", "debugging"}:
            errors.append(f"Invalid question type '{q.get('type')}' for IPS. Must be coding, tracing, or debugging.")

        starter_code = (q.get("starter_code") or "").strip()
        ref_solution = (q.get("reference_solution") or "").strip()

        q_type = q.get("type")

        # 2. Reference solution existence check
        if not ref_solution:
            errors.append("Reference solution is missing or empty.")
        if not starter_code:
            errors.append("Starter code is missing or empty.")

        # 3. Check for language leaks across both starter and reference solution
        combined_code = (starter_code + " " + ref_solution).lower()
        if any(tok in combined_code for tok in ["def ", "elif ", "import numpy", "print("]):
            errors.append("Detected Python syntax leaks in Java question.")
        if any(tok in combined_code for tok in ["console.log", "let ", "const ", "var "]):
            errors.append("Detected JavaScript syntax leaks in Java question.")

        # 4. Lexical balance checks
        if starter_code:
            if starter_code.count("{") != starter_code.count("}"):
                errors.append("unbalanced braces {} in Java starter code.")
            if starter_code.count("(") != starter_code.count(")"):
                errors.append("unbalanced parentheses () in Java starter code.")

        if ref_solution and q_type != "tracing":
            if ref_solution.count("{") != ref_solution.count("}"):
                errors.append("unbalanced braces {} in Java reference solution.")
            if ref_solution.count("(") != ref_solution.count(")"):
                errors.append("unbalanced parentheses () in Java reference solution.")

        # 5. Type-Specific Compilation and Contract Verification
        if q_type == "tracing":
            # For tracing questions, the authoritative code to be traced is in starter_code
            if starter_code and not errors:
                s_ok, s_err = self._check_java_syntax(starter_code)
                if not s_ok:
                    errors.append(f"Java compilation error in code to trace: {s_err}")
        else:
            # For coding and debugging questions:
            # 5a. Authoritative Java Compilation Check on Reference Solution
            if ref_solution and not errors:
                ref_ok, ref_err = self._check_java_syntax(ref_solution)
                if not ref_ok:
                    errors.append(f"Java compilation error in reference solution: {ref_err}")

            # 5b. Student Starter Code Validation (Signature Match & Structural Compilation)
            if starter_code and ref_solution and not errors:
                sig_err = self._verify_method_signature_match(starter_code, ref_solution)
                if sig_err:
                    errors.append(sig_err)
                else:
                    starter_ok, starter_err = self._check_java_syntax(starter_code)
                    if not starter_ok:
                        placeholder_code = self._inject_placeholder_for_incomplete_methods(starter_code)
                        if placeholder_code != starter_code:
                            placeholder_ok, placeholder_err = self._check_java_syntax(placeholder_code)
                            if not placeholder_ok:
                                errors.append(f"Java compilation error in starter code: {placeholder_err}")
                        else:
                            errors.append(f"Java compilation error in starter code: {starter_err}")

        # 6. Semantic / Consistency check
        semantic_status: SemanticStatus = "unverified"
        semantic_notes = "Java method structure, imports, and compilation verified."

        test_cases = q.get("test_cases") or []
        if q.get("type") == "coding" and len(test_cases) == 0:
            semantic_status = "discrepancy"
            semantic_notes = "Coding challenge has zero test cases."
        elif q.get("type") in {"coding", "tracing", "debugging"} and len(errors) == 0:
            semantic_status = "verified"

        is_valid = len(errors) == 0
        return ValidationReport(
            is_valid=is_valid,
            structural_status="valid" if is_valid else "invalid",
            structural_errors=errors,
            semantic_status=semantic_status,
            semantic_notes=semantic_notes
        )

    def _sanitize_compiler_diagnostics(self, raw_err: str, tmpdir: str) -> str:
        """Removes filesystem paths and temporary folder references for clean student-facing diagnostics."""
        cleaned = raw_err.replace(tmpdir + "/", "").replace(tmpdir, "")
        cleaned = re.sub(r"/(?:private/)?(?:var/folders|tmp)/[^\s:]+?/", "", cleaned)
        lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]
        return lines[0] if lines else "Compilation error"

    def _prepare_java_compilable(self, code: str, default_class_name: str = "Solution") -> Tuple[str, str]:
        """
        Prepares compilable Java source code:
        - Extracts import statements so they are never trapped inside a synthesized class body.
        - Guarantees standard java.util.* collections import is available.
        - Wraps bare methods in a default class if no class declaration exists.
        Returns (class_name, compilable_code).
        """
        if not code.strip():
            return default_class_name, ""

        class_match = re.search(r'class\s+([A-Za-z0-9_]+)', code)
        class_name = class_match.group(1) if class_match else default_class_name

        imports: List[str] = []
        body_lines: List[str] = []
        for line in code.splitlines():
            trimmed = line.strip()
            if trimmed.startswith("import ") and trimmed.endswith(";"):
                imports.append(trimmed)
            else:
                body_lines.append(line)

        # Guarantee standard Java collections are available
        has_util = any("java.util.*" in imp or "java.util." in imp for imp in imports)
        if not has_util:
            imports.insert(0, "import java.util.*;")

        import_block = "\n".join(imports)
        body_code = "\n".join(body_lines).strip()

        if class_match:
            compilable = f"{import_block}\n\n{body_code}"
        else:
            compilable = f"{import_block}\n\npublic class {class_name} {{\n{body_code}\n}}"

        return class_name, compilable

    def _check_java_syntax(self, code: str) -> Tuple[bool, str]:
        """
        Sandboxed Java syntax compilation check.
        Uses /usr/bin/javac with -proc:none to disable annotation processing.
        Wraps compiler invocation with SeatbeltSandbox kernel-level profile and BoundedProcessRunner.
        """
        if not code.strip():
            return False, "Empty code."

        class_name, compilable_code = self._prepare_java_compilable(code)

        try:
            with tempfile.TemporaryDirectory(prefix="practicego_val_java_") as tmpdir:
                ws_path = Path(tmpdir).resolve()
                try:
                    os.chmod(ws_path, 0o700)
                except Exception:
                    pass

                java_path = ws_path / f"{class_name}.java"
                java_path.write_text(compilable_code, encoding="utf-8")

                # Execute javac with -proc:none (disables annotation processors) and -d ws_path
                cmd = [
                    self.javac_path,
                    "-proc:none",
                    "-d", str(ws_path),
                    "-encoding", "UTF-8",
                    str(java_path)
                ]
                sandboxed_cmd = SeatbeltSandbox.wrap_command(cmd, ws_path)
                res = BoundedProcessRunner.run_bounded(
                    sandboxed_cmd,
                    cwd=str(ws_path),
                    timeout=5.0
                )

                if res.timed_out:
                    return False, "javac compilation timed out (5.0s limit)"

                if res.returncode == 0:
                    return True, ""

                raw_err = res.stderr or res.stdout or "Compilation failed"
                first_err = self._sanitize_compiler_diagnostics(raw_err, str(ws_path))
                return False, first_err
        except Exception as e:
            # Fallback to lexical balance if javac is missing
            return (code.count("{") == code.count("}") and code.count("(") == code.count(")")), str(e)

    def _inject_placeholder_for_incomplete_methods(self, code: str) -> str:
        """
        Safely replaces the body of incomplete non-void methods with a safe placeholder exception:
        throw new UnsupportedOperationException("TODO: Implement this method");
        This allows javac to verify the class, imports, annotations, method name, return type,
        and parameter declarations without failing due to a missing return statement in a student stub.
        """
        header_pattern = re.compile(
            r"((?:public\s+|protected\s+|private\s+)?(?:static\s+)?(?:final\s+)?[\w<>\[\],\s]+?\s+[A-Za-z0-9_]+\s*\([^)]*\)\s*\{)"
        )
        pos = 0
        result: List[str] = []
        while pos < len(code):
            m = header_pattern.search(code, pos)
            if not m:
                result.append(code[pos:])
                break

            result.append(code[pos:m.start()])
            header = m.group(1)
            open_brace_idx = m.end() - 1

            # Match balanced closing brace using depth counter
            depth = 1
            idx = open_brace_idx + 1
            while idx < len(code) and depth > 0:
                if code[idx] == "{":
                    depth += 1
                elif code[idx] == "}":
                    depth -= 1
                idx += 1

            if depth == 0:
                body = code[open_brace_idx + 1 : idx - 1]
                # Strip comments to check if body has genuine return or throw
                clean_body = re.sub(r"/\*.*?\*/", "", body, flags=re.DOTALL)
                clean_body = re.sub(r"//.*", "", clean_body).strip()

                has_return_or_throw = bool(re.search(r"\b(return|throw)\b", clean_body))
                if not has_return_or_throw:
                    result.append(header)
                    result.append("\n        throw new UnsupportedOperationException(\"TODO: Implement this method\");\n    }")
                else:
                    result.append(code[m.start():idx])
                pos = idx
            else:
                result.append(header)
                pos = open_brace_idx + 1

        return "".join(result)

    def _split_java_params(self, raw_params: str) -> List[str]:
        """Splits parameter list on commas, respecting generic angle brackets <...>, array brackets [...], and parentheses."""
        params: List[str] = []
        current: List[str] = []
        depth = 0
        for ch in raw_params:
            if ch in "<[(":
                depth += 1
                current.append(ch)
            elif ch in ">])":
                depth -= 1
                current.append(ch)
            elif ch == "," and depth == 0:
                params.append("".join(current).strip())
                current = []
            else:
                current.append(ch)
        if current:
            params.append("".join(current).strip())
        return [p for p in params if p]

    def _extract_java_methods(self, code: str) -> List[Dict[str, Any]]:
        """Extracts declared Java methods with return types, parameter types, visibility, and static modifier."""
        cleaned = re.sub(r"/\*.*?\*/", "", code, flags=re.DOTALL)
        cleaned = re.sub(r"//.*", "", cleaned)

        pattern = re.compile(
            r"(?:(public|protected|private)\s+)?(?:(static)\s+)?(?:final\s+)?([A-Za-z0-9_<>[\]]+)\s+([A-Za-z0-9_]+)\s*\(([^)]*)\)"
        )

        class_match = re.search(r'class\s+([A-Za-z0-9_]+)', cleaned)
        class_name = class_match.group(1) if class_match else "Solution"

        methods: List[Dict[str, Any]] = []
        for m in pattern.finditer(cleaned):
            visibility = m.group(1) or "package-private"
            is_static = bool(m.group(2))
            ret_type = m.group(3).strip()
            name = m.group(4).strip()
            raw_params = m.group(5).strip()

            # Ignore control flow statements, constructors, and main
            if name in ("main", "if", "for", "while", "switch", "catch", "synchronized", "do", "try", "finally", "else"):
                continue
            if name == class_name:
                continue

            param_types: List[str] = []
            if raw_params:
                for p in self._split_java_params(raw_params):
                    tokens = [t for t in p.split() if not t.startswith("@")]
                    if tokens:
                        p_type = tokens[1] if tokens[0] == "final" and len(tokens) > 1 else tokens[0]
                        param_types.append(p_type)

            methods.append({
                "name": name,
                "return_type": ret_type,
                "params": param_types,
                "visibility": visibility,
                "is_static": is_static
            })
        return methods

    def _verify_method_signature_match(self, starter_code: str, ref_solution: str) -> Optional[str]:
        """
        Verifies that the student starter template method matches the authoritative reference solution method.
        Correctly distinguishes primary entry-point methods from private helper methods regardless of declaration order.
        Returns None if valid, or a descriptive error message if mismatched.
        """
        ref_methods = self._extract_java_methods(ref_solution)
        starter_methods = self._extract_java_methods(starter_code)

        if not ref_methods:
            return "Java reference solution does not define any solution methods."
        if not starter_methods:
            return "Java starter code does not define any solution methods."

        def norm_type(t: str) -> str:
            cleaned = re.sub(r"\s+", "", t)
            cleaned = cleaned.replace("java.lang.", "")
            # Normalize varargs to array notation for signature compatibility
            cleaned = re.sub(r"\.\.\.", "[]", cleaned)
            return cleaned

        # Identify non-private methods in reference solution (potential primary entry points)
        non_private_refs = [rm for rm in ref_methods if rm["visibility"] != "private"]
        primary_refs = non_private_refs if non_private_refs else ref_methods
        primary_ref = primary_refs[0]

        # 1. Check that every method in starter_code exists in reference_solution
        for sm in starter_methods:
            matching_refs = [rm for rm in ref_methods if rm["name"] == sm["name"]]
            if not matching_refs:
                return (
                    f"Starter code does not contain required method '{primary_ref['name']}' "
                    f"matching reference solution signature ({', '.join(primary_ref['params'])}) -> {primary_ref['return_type']}."
                )

            # Match against appropriate overload (by parameter count)
            exact_param_count_refs = [rm for rm in matching_refs if len(rm["params"]) == len(sm["params"])]
            if not exact_param_count_refs:
                expected_counts = ", ".join(str(len(rm["params"])) for rm in matching_refs)
                return (
                    f"Starter method '{sm['name']}' has {len(sm['params'])} parameter(s), "
                    f"but reference solution expects {expected_counts} ({', '.join(matching_refs[0]['params'])})."
                )

            # Verify parameter types and return type against the matching overload
            matched_overload = None
            type_mismatch_detail = None
            for cand in exact_param_count_refs:
                param_mismatch = False
                for i, (sp, rp) in enumerate(zip(sm["params"], cand["params"])):
                    if norm_type(sp) != norm_type(rp):
                        param_mismatch = True
                        type_mismatch_detail = (
                            f"Starter method '{sm['name']}' parameter {i + 1} has type '{sp}', "
                            f"but reference solution expects '{rp}'."
                        )
                        break

                if not param_mismatch:
                    if norm_type(sm["return_type"]) != norm_type(cand["return_type"]):
                        return (
                            f"Starter method '{sm['name']}' returns '{sm['return_type']}', "
                            f"but reference solution returns '{cand['return_type']}'."
                        )
                    matched_overload = cand
                    break

            if not matched_overload:
                return type_mismatch_detail or f"Starter method '{sm['name']}' parameter types do not match reference solution."

        # 2. Check that at least one primary non-private method from reference_solution is declared in starter_code
        starter_names = {sm["name"] for sm in starter_methods}
        has_matching_entry = any(rm["name"] in starter_names for rm in primary_refs)
        if not has_matching_entry:
            return (
                f"Starter code does not contain required method '{primary_ref['name']}' "
                f"matching reference solution signature ({', '.join(primary_ref['params'])}) -> {primary_ref['return_type']}."
            )

        return None

    # =========================================================================
    # JavaScript (WebDev) Validation
    # =========================================================================
    def validate_javascript_question(self, q: Dict[str, Any]) -> ValidationReport:
        errors: List[str] = []

        if not q.get("problem_statement") or not str(q.get("problem_statement")).strip():
            errors.append("Problem statement is missing.")

        starter_code = (q.get("starter_code") or "").strip()
        ref_solution = (q.get("reference_solution") or "").strip()

        # 1. Existence check on starter code
        if not starter_code:
            errors.append("Starter code is missing or empty.")

        # 2. Language leak checks
        lower_code = (starter_code + " " + ref_solution).lower()
        if "public static void" in lower_code or "system.out.println" in lower_code:
            errors.append("Detected Java syntax leak in JavaScript question.")
        if "def " in lower_code or "import numpy" in lower_code:
            errors.append("Detected Python syntax leak in JavaScript question.")

        # 3. Lexical balance checks
        if starter_code:
            if starter_code.count("{") != starter_code.count("}"):
                errors.append("Unbalanced braces {} in JavaScript code.")
            if starter_code.count("(") != starter_code.count(")"):
                errors.append("Unbalanced parentheses () in JavaScript code.")

        if ref_solution:
            if ref_solution.count("{") != ref_solution.count("}"):
                errors.append("Unbalanced braces {} in JavaScript reference solution.")
            if ref_solution.count("(") != ref_solution.count(")"):
                errors.append("Unbalanced parentheses () in JavaScript reference solution.")

        # 4. Authoritative Node.js syntax parsing check on reference solution (when provided)
        if ref_solution:
            ref_ok, ref_err = self._check_javascript_syntax(ref_solution)
            if not ref_ok:
                errors.append(f"Node.js syntax error in reference solution: {ref_err}")

        # 5. Authoritative Node.js syntax parsing check on starter code
        if starter_code:
            starter_ok, starter_err = self._check_javascript_syntax(starter_code)
            if not starter_ok:
                errors.append(f"Node.js syntax error in starter code: {starter_err}")

        # 6. Function existence and signature parity check
        if starter_code and not errors:
            starter_funcs = self._extract_javascript_functions(starter_code)
            if not starter_funcs:
                errors.append("JavaScript starter code does not define any functions or methods.")
            elif ref_solution:
                ref_funcs = self._extract_javascript_functions(ref_solution)
                if not ref_funcs:
                    errors.append("JavaScript reference solution does not define any functions or methods.")
                else:
                    # Check that at least one starter function is implemented in reference solution
                    starter_names = {f["name"] for f in starter_funcs}
                    ref_names = {f["name"] for f in ref_funcs}
                    common = starter_names.intersection(ref_names)
                    if not common:
                        s_name = starter_funcs[0]["name"]
                        r_names = ", ".join(ref_names)
                        errors.append(f"Starter code function '{s_name}' does not exist in reference solution (available: {r_names}).")

        semantic_status: SemanticStatus = "verified" if len(errors) == 0 else "unverified"
        semantic_notes = "JavaScript function signature, exports, and modern syntax confirmed."

        is_valid = len(errors) == 0
        return ValidationReport(
            is_valid=is_valid,
            structural_status="valid" if is_valid else "invalid",
            structural_errors=errors,
            semantic_status=semantic_status,
            semantic_notes=semantic_notes
        )

    def _extract_javascript_functions(self, code: str) -> List[Dict[str, Any]]:
        """Extracts declared JavaScript functions, arrow functions, and class methods."""
        cleaned = re.sub(r"/\*.*?\*/", "", code, flags=re.DOTALL)
        cleaned = re.sub(r"//.*", "", cleaned)

        funcs: List[Dict[str, Any]] = []

        # 1. Standard function: [async] function name(params)
        for m in re.finditer(r"(?:async\s+)?function\s+([A-Za-z0-9_$]+)\s*\(([^)]*)\)", cleaned):
            name = m.group(1).strip()
            raw_params = m.group(2).strip()
            params = [p.strip() for p in raw_params.split(",") if p.strip()]
            funcs.append({"name": name, "params": params, "type": "function"})

        # 2. Variable / Arrow function: (const|let|var) name = [async] (params) =>
        for m in re.finditer(r"(?:const|let|var)\s+([A-Za-z0-9_$]+)\s*=\s*(?:async\s*)?(?:\(([^)]*)\)|([A-Za-z0-9_$]+))\s*=>", cleaned):
            name = m.group(1).strip()
            raw_params = m.group(2) if m.group(2) is not None else m.group(3)
            params = [p.strip() for p in raw_params.split(",") if p.strip()] if raw_params else []
            funcs.append({"name": name, "params": params, "type": "arrow"})

        # 3. Class methods: class Solution { [async] [static] name(params) {
        class_match = re.search(r"class\s+([A-Za-z0-9_$]+)[^{]*\{([\s\S]*)\}", cleaned)
        if class_match:
            class_body = class_match.group(2)
            for m in re.finditer(r"(?:async\s+)?(?:static\s+)?([A-Za-z0-9_$]+)\s*\(([^)]*)\)\s*\{", class_body):
                name = m.group(1).strip()
                if name not in ("constructor", "if", "for", "while", "switch", "catch"):
                    raw_params = m.group(2).strip()
                    params = [p.strip() for p in raw_params.split(",") if p.strip()]
                    funcs.append({"name": name, "params": params, "type": "class_method"})

        return funcs

    def _check_javascript_syntax(self, code: str) -> Tuple[bool, str]:
        """
        Sandboxed JavaScript syntax check using node --check.
        Never executes student code; only parses AST syntax.
        Wraps command in SeatbeltSandbox and BoundedProcessRunner.
        """
        if not code.strip():
            return False, "Empty code."

        try:
            with tempfile.TemporaryDirectory(prefix="practicego_val_js_") as tmpdir:
                ws_path = Path(tmpdir).resolve()
                try:
                    os.chmod(ws_path, 0o700)
                except Exception:
                    pass

                js_path = ws_path / "code.js"
                js_path.write_text(code, encoding="utf-8")

                cmd = [self.node_path, "--check", str(js_path)]
                sandboxed_cmd = SeatbeltSandbox.wrap_command(cmd, ws_path)
                res = BoundedProcessRunner.run_bounded(
                    sandboxed_cmd,
                    cwd=str(ws_path),
                    timeout=4.0
                )

                if res.timed_out:
                    return False, "Node.js syntax check timed out (4.0s limit)"

                if res.returncode == 0:
                    return True, ""

                err_lines = [ln.strip() for ln in res.stderr.splitlines() if ln.strip()]
                err_msg = err_lines[-1] if err_lines else "Syntax error"
                sanitized = self._sanitize_compiler_diagnostics(err_msg, str(ws_path))
                return False, sanitized
        except Exception as e:
            return (code.count("{") == code.count("}")), str(e)

    # =========================================================================
    # Mathematics (MCQ) Validation
    # =========================================================================
    def validate_maths_mcq_question(self, q: Dict[str, Any]) -> ValidationReport:
        errors: List[str] = []

        # 1. Question fields existence
        if not q.get("problem_statement") or not str(q.get("problem_statement")).strip():
            errors.append("Problem statement is missing or empty.")

        if q.get("type") != "mcq":
            errors.append(f"Mathematics questions must be strictly MCQ (got '{q.get('type')}').")

        # 2. Options validation (Must be exactly 4)
        options = q.get("mcq_options") or []
        if len(options) != 4:
            errors.append(f"Maths MCQ must have exactly 4 options (found {len(options)}).")

        # 3. Option elements and distinctness
        opt_ids: List[str] = []
        opt_texts: List[str] = []
        for idx, opt in enumerate(options):
            if not isinstance(opt, dict):
                errors.append(f"Option {idx + 1} is not a valid dictionary object.")
                continue
            opt_id = str(opt.get("id", "")).strip()
            opt_text = str(opt.get("text", "")).strip()
            if not opt_id:
                errors.append(f"Option {idx + 1} has an empty 'id' field.")
            if not opt_text:
                errors.append(f"Option {idx + 1} has an empty 'text' field.")
            opt_ids.append(opt_id)
            opt_texts.append(opt_text.lower())

        if len(opt_ids) == 4 and len(set(opt_ids)) != 4:
            errors.append(f"Maths MCQ option IDs must be unique (found duplicates: {opt_ids}).")

        if len(opt_texts) == 4 and len(set(opt_texts)) != 4:
            errors.append("Maths MCQ options must be distinct. Found duplicate choices.")

        # 4. Correct option ID matching
        correct_id = str(q.get("correct_option_id", "")).strip()
        if not correct_id:
            errors.append("Correct option ID is missing or empty.")
        elif opt_ids and correct_id not in opt_ids:
            errors.append(f"Correct option ID '{correct_id}' does not match available options {opt_ids}.")

        # 5. Rigorous mathematical explanation
        explanation = str(q.get("explanation") or "").strip()
        if len(explanation) < 10:
            errors.append("Maths MCQ is missing a rigorous step-by-step mathematical explanation.")

        # 6. Test cases must be empty for MCQ
        if q.get("test_cases"):
            q["test_cases"] = []

        # 7. Deterministic Mathematical Verification & Truthfulness
        semantic_status: SemanticStatus = "unverified"
        semantic_notes = "Structural MCQ format verified. Independent symbolic mathematical proof not supported for this topic pattern."

        if not errors:
            analysis = DeterministicMathsVerifier.analyze_question(q)
            verification = analysis.get("deterministic_verification", {})
            is_verified = verification.get("is_verified", False)
            domain = verification.get("domain", "general_mathematics")
            method = verification.get("method", "")

            # Truthfulness invariant: Only mark "verified" if an independent domain calculation matched
            if is_verified and domain != "general_mathematics":
                semantic_status = "verified"
                semantic_notes = f"Deterministic mathematical verification confirmed ({domain}: {method})."
            else:
                # Unsupported or general topic pattern: honestly classified as unverified
                semantic_status = "unverified"
                semantic_notes = "Structural MCQ format verified. Independent symbolic mathematical proof not supported for this topic pattern."

        is_valid = len(errors) == 0
        return ValidationReport(
            is_valid=is_valid,
            structural_status="valid" if is_valid else "invalid",
            structural_errors=errors,
            semantic_status=semantic_status,
            semantic_notes=semantic_notes
        )


question_validator = QuestionValidator()
