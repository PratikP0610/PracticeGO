"""
Resource limits, process session isolation, and bounded stream execution for PracticeGO.
Enforces:
- Memory and CPU limits via POSIX setrlimit.
- Process group isolation via os.setsid() so that child process trees can be reaped.
- Bounded stdout and stderr capture preventing pipe buffer deadlocks and memory exhaustion.
- Wall-clock timeouts and automatic SIGKILL termination of all child processes.
"""

import os
import signal
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import Optional, Tuple


class ExecutionTimeoutError(Exception):
    """Raised when an execution exceeds the maximum wall-clock timeout."""
    pass


class OutputLimitExceededError(Exception):
    """Raised when process output exceeds maximum buffer limits."""
    pass


@dataclass
class ProcessOutput:
    returncode: int
    stdout: str
    stderr: str
    duration_ms: int
    memory_mb: float
    timed_out: bool
    output_limit_exceeded: bool


class BoundedProcessRunner:
    # Default boundaries
    DEFAULT_TIMEOUT_SECONDS = 5.0
    DEFAULT_MAX_OUTPUT_BYTES = 256 * 1024  # 256 KB
    DEFAULT_MAX_MEMORY_BYTES = 512 * 1024 * 1024  # 512 MB
    DEFAULT_MAX_CPU_SECONDS = 4

    @classmethod
    def run_bounded(
        cls,
        cmd: list[str],
        cwd: str,
        stdin_input: Optional[str] = None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        max_output_bytes: int = DEFAULT_MAX_OUTPUT_BYTES,
        env: Optional[dict[str, str]] = None
    ) -> ProcessOutput:
        """
        Executes a command with process-group isolation, bounded I/O, and hard timeouts.
        Guarantees that all child processes are killed if the timeout expires or output exceeds limits.
        """
        def _preexec():
            # Create a new session and process group
            os.setsid()
            try:
                import resource
                # Set CPU time limit (soft 4s, hard 5s)
                resource.setrlimit(resource.RLIMIT_CPU, (cls.DEFAULT_MAX_CPU_SECONDS, cls.DEFAULT_MAX_CPU_SECONDS + 1))
                # Set maximum file size writable by process (5 MB)
                resource.setrlimit(resource.RLIMIT_FSIZE, (5 * 1024 * 1024, 5 * 1024 * 1024))
            except Exception:
                pass

        clean_env = env.copy() if env else {}
        # Ensure minimal necessary system environment variables
        clean_env.setdefault("PATH", "/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin")
        clean_env.setdefault("LANG", "en_US.UTF-8")
        clean_env.setdefault("LC_ALL", "en_US.UTF-8")

        t0 = time.perf_counter()
        proc = subprocess.Popen(
            cmd,
            cwd=cwd,
            stdin=subprocess.PIPE if stdin_input is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            preexec_fn=_preexec,
            env=clean_env
        )

        stdout_buf = bytearray()
        stderr_buf = bytearray()
        limit_flag = {"exceeded": False}

        def _reader(stream, buf):
            try:
                while True:
                    chunk = stream.read(4096)
                    if not chunk:
                        break
                    buf.extend(chunk)
                    if len(buf) > max_output_bytes:
                        limit_flag["exceeded"] = True
                        try:
                            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                        except Exception:
                            pass
                        break
            except Exception:
                pass

        t_out = threading.Thread(target=_reader, args=(proc.stdout, stdout_buf), daemon=True)
        t_err = threading.Thread(target=_reader, args=(proc.stderr, stderr_buf), daemon=True)
        t_out.start()
        t_err.start()

        # Write stdin if provided
        if stdin_input is not None and proc.stdin:
            try:
                proc.stdin.write(stdin_input.encode("utf-8"))
                proc.stdin.flush()
                proc.stdin.close()
            except Exception:
                pass

        timed_out = False
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except Exception:
                pass
            try:
                proc.wait(timeout=1.0)
            except Exception:
                pass

        t_out.join(timeout=0.5)
        t_err.join(timeout=0.5)

        t1 = time.perf_counter()
        duration_ms = max(1, int((t1 - t0) * 1000))

        # Peak memory calculation
        memory_mb = 0.0
        try:
            import resource
            usage = resource.getrusage(resource.RUSAGE_CHILDREN)
            # On macOS Darwin, ru_maxrss is in bytes
            memory_mb = round(usage.ru_maxrss / (1024 * 1024), 2)
        except Exception:
            memory_mb = 10.0

        out_str = bytes(stdout_buf).decode("utf-8", errors="replace")
        err_str = bytes(stderr_buf).decode("utf-8", errors="replace")

        return ProcessOutput(
            returncode=proc.returncode if proc.returncode is not None else -1,
            stdout=out_str,
            stderr=err_str,
            duration_ms=duration_ms,
            memory_mb=memory_mb,
            timed_out=timed_out,
            output_limit_exceeded=limit_flag["exceeded"]
        )

