"""
Isolated Java Execution Engine for PracticeGO (IPS Subject).
Compiles and executes student Java code strictly inside the macOS Seatbelt sandbox:
- Pre-compilation syntax & type check via /usr/bin/javac.
- Reflection-based test harness for method solutions or stdin execution for main classes.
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


class JavaCompilationError(Exception):
    def __init__(self, message: str, raw_output: str = ""):
        super().__init__(message)
        self.message = message
        self.raw_output = raw_output


class JavaExecutor:
    JAVAC_PATH = "/usr/bin/javac" if os.path.exists("/usr/bin/javac") else (shutil.which("javac") or "javac")
    JAVA_PATH = "/usr/bin/java" if os.path.exists("/usr/bin/java") else (shutil.which("java") or "java")

    @classmethod
    def get_javac_path(cls) -> str:
        try:
            from app.services.sandbox.runtime_detector import RuntimeDetector
            _, jc_path, _ = RuntimeDetector.resolve_java()
            if jc_path:
                return jc_path
        except Exception:
            pass
        return cls.JAVAC_PATH

    @classmethod
    def get_java_path(cls) -> str:
        try:
            from app.services.sandbox.runtime_detector import RuntimeDetector
            j_path, _, _ = RuntimeDetector.resolve_java()
            if j_path:
                return j_path
        except Exception:
            pass
        return cls.JAVA_PATH

    @classmethod
    def execute_java_solution(
        cls,
        student_code: str,
        test_inputs: List[str],
        timeout_seconds: float = 4.0
    ) -> Tuple[Optional[str], List[Dict[str, Any]]]:
        """
        Compiles student code once, then runs each test input inside an isolated ephemeral workspace.
        Returns (compilation_error_str, list_of_run_results).
        Each run result contains:
          - stdout: str
          - stderr: str
          - returncode: int
          - duration_ms: int
          - memory_mb: float
          - timed_out: bool
          - output_limit_exceeded: bool
        """
        # Determine class name
        class_match = re.search(r'class\s+([A-Za-z0-9_]+)', student_code)
        class_name = class_match.group(1) if class_match else "Solution"

        # Create isolated temporary workspace with strict permissions
        with tempfile.TemporaryDirectory(prefix="practicego_java_") as ws_dir:
            ws_path = Path(ws_dir).resolve()
            os.chmod(ws_path, 0o700)

            source_file = ws_path / f"{class_name}.java"
            source_file.write_text(student_code, encoding="utf-8")

            # 1. Compile Student Code
            compile_cmd = [cls.get_javac_path(), "-d", str(ws_path), "-encoding", "UTF-8", str(source_file)]
            sandboxed_compile_cmd = SeatbeltSandbox.wrap_command(compile_cmd, ws_path)

            compile_res = BoundedProcessRunner.run_bounded(
                sandboxed_compile_cmd,
                cwd=str(ws_path),
                timeout=6.0
            )

            if compile_res.returncode != 0 or compile_res.timed_out:
                raw_err = compile_res.stderr or compile_res.stdout or "Compilation failed"
                sanitized = cls._sanitize_diagnostics(raw_err, str(ws_path), class_name)
                return sanitized, []

            # 2. Check if class has public static void main
            has_main = bool(re.search(r'public\s+static\s+void\s+main\s*\(', student_code))

            runner_class_name = class_name
            if not has_main:
                # Synthesize reflection runner
                runner_code = cls._generate_reflection_runner(class_name)
                runner_file = ws_path / "PracticeGoRunner.java"
                runner_file.write_text(runner_code, encoding="utf-8")

                runner_compile_cmd = [cls.get_javac_path(), "-cp", str(ws_path), "-d", str(ws_path), "-encoding", "UTF-8", str(runner_file)]
                runner_sandboxed = SeatbeltSandbox.wrap_command(runner_compile_cmd, ws_path)
                r_comp = BoundedProcessRunner.run_bounded(runner_sandboxed, cwd=str(ws_path), timeout=5.0)
                if r_comp.returncode != 0:
                    raw_err = r_comp.stderr or "Harness compilation failed"
                    return f"Harness preparation error: {raw_err}", []
                runner_class_name = "PracticeGoRunner"

            # 3. Execute Each Test Case
            results: List[Dict[str, Any]] = []
            for inp in test_inputs:
                clean_input = inp.strip()

                if has_main:
                    # Run main with input piped via stdin
                    run_cmd = [cls.get_java_path(), "-Xmx256m", "-cp", str(ws_path), runner_class_name]
                    sandboxed_run_cmd = SeatbeltSandbox.wrap_command(run_cmd, ws_path)
                    exec_res = BoundedProcessRunner.run_bounded(
                        sandboxed_run_cmd,
                        cwd=str(ws_path),
                        stdin_input=clean_input,
                        timeout=timeout_seconds
                    )
                else:
                    # Run reflection runner with input as argument
                    run_cmd = [cls.get_java_path(), "-Xmx256m", "-cp", str(ws_path), runner_class_name, clean_input]
                    sandboxed_run_cmd = SeatbeltSandbox.wrap_command(run_cmd, ws_path)
                    exec_res = BoundedProcessRunner.run_bounded(
                        sandboxed_run_cmd,
                        cwd=str(ws_path),
                        timeout=timeout_seconds
                    )

                sanitized_out = exec_res.stdout.strip()
                sanitized_err = cls._sanitize_diagnostics(exec_res.stderr.strip(), str(ws_path), class_name)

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
    def _sanitize_diagnostics(cls, raw: str, ws_path: str, class_name: str) -> str:
        """Removes local filesystem paths and normalizes compiler messages for student display."""
        cleaned = raw.replace(ws_path + "/", "")
        cleaned = cleaned.replace(ws_path, "")
        # Remove any lingering private tmp prefixes
        cleaned = re.sub(r'/private/tmp/practicego_[a-zA-Z0-9_]+/', '', cleaned)
        return cleaned.strip()

    @classmethod
    def _generate_reflection_runner(cls, target_class: str) -> str:
        return f"""
import java.lang.reflect.*;
import java.util.*;

public class PracticeGoRunner {{
    public static void main(String[] args) throws Exception {{
        String fullInput = args.length > 0 ? args[0] : "";
        Class<?> clazz = Class.forName("{target_class}");
        Constructor<?> ctor = clazz.getDeclaredConstructor();
        ctor.setAccessible(true);
        Object instance = ctor.newInstance();
        
        Method targetMethod = null;
        for (Method m : clazz.getDeclaredMethods()) {{
            if (Modifier.isPublic(m.getModifiers()) && !m.getName().equals("main")) {{
                targetMethod = m;
                break;
            }}
        }}
        if (targetMethod == null) {{
            // Check package-private or any method if only one method exists
            Method[] methods = clazz.getDeclaredMethods();
            for (Method m : methods) {{
                if (!m.getName().equals("main") && !m.getName().contains("$")) {{
                    targetMethod = m;
                    targetMethod.setAccessible(true);
                    break;
                }}
            }}
        }}

        if (targetMethod == null) {{
            System.err.println("No solution method found in class {target_class}.");
            System.exit(1);
        }}

        Class<?>[] paramTypes = targetMethod.getParameterTypes();
        Object[] invokeArgs = new Object[paramTypes.length];
        
        String[] tokens;
        if (paramTypes.length > 1) {{
            if (fullInput.contains(";")) tokens = fullInput.split(";");
            else if (fullInput.contains("\\n")) tokens = fullInput.split("\\n");
            else tokens = new String[]{{fullInput}};
        }} else {{
            tokens = new String[]{{fullInput}};
        }}

        for (int i = 0; i < paramTypes.length; i++) {{
            String val = i < tokens.length ? tokens[i].trim() : "";
            invokeArgs[i] = parseArg(paramTypes[i], val);
        }}

        try {{
            Object result = targetMethod.invoke(instance, invokeArgs);
            printResult(result);
        }} catch (InvocationTargetException ite) {{
            Throwable cause = ite.getCause() != null ? ite.getCause() : ite;
            System.err.println("Runtime Exception: " + cause.getClass().getSimpleName() + ": " + cause.getMessage());
            System.exit(1);
        }}
    }}

    private static Object parseArg(Class<?> t, String s) {{
        // Strip parameter name prefix like "nums = [1, 2]"
        if (s.contains("=")) {{
            s = s.substring(s.indexOf("=") + 1).trim();
        }}

        if (t == int[].class) {{
            String c = s.replace("[", "").replace("]", "").trim();
            if (c.isEmpty()) return new int[0];
            String[] p = c.split(",");
            int[] arr = new int[p.length];
            for (int i = 0; i < p.length; i++) arr[i] = Integer.parseInt(p[i].trim());
            return arr;
        }} else if (t == int.class || t == Integer.class) {{
            return Integer.parseInt(s.trim());
        }} else if (t == long.class || t == Long.class) {{
            return Long.parseLong(s.trim());
        }} else if (t == boolean.class || t == Boolean.class) {{
            return Boolean.parseBoolean(s.trim());
        }} else if (t == double.class || t == Double.class) {{
            return Double.parseDouble(s.trim());
        }} else if (t == String[].class) {{
            String c = s.replace("[", "").replace("]", "").replace("\\\"", "").trim();
            if (c.isEmpty()) return new String[0];
            String[] p = c.split(",");
            for (int i = 0; i < p.length; i++) p[i] = p[i].trim();
            return p;
        }} else {{
            String clean = s.trim();
            if (clean.startsWith("\\\"") && clean.endsWith("\\\"") && clean.length() >= 2) {{
                clean = clean.substring(1, clean.length() - 1);
            }}
            return clean;
        }}
    }}

    private static void printResult(Object res) {{
        if (res == null) {{
            System.out.println("null");
        }} else if (res instanceof int[]) {{
            System.out.println(Arrays.toString((int[]) res));
        }} else if (res instanceof long[]) {{
            System.out.println(Arrays.toString((long[]) res));
        }} else if (res instanceof boolean[]) {{
            System.out.println(Arrays.toString((boolean[]) res));
        }} else if (res instanceof Object[]) {{
            System.out.println(Arrays.toString((Object[]) res));
        }} else {{
            System.out.println(res);
        }}
    }}
}}
"""
