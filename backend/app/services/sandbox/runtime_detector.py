"""
Robust Academic Execution Runtime Detector for PracticeGO (macOS Apple Silicon).
Guarantees:
- Never depends solely on GUI application inheriting shell PATH.
- Probes explicit, prioritized Apple Silicon and macOS system paths.
- Validates executable existence, permissions, and runtime version output.
- Exposes verified binary paths to JavaExecutor and JavaScriptExecutor.
- Returns detailed diagnostic report for frontend Settings / Readiness state.
"""

import glob
import logging
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

logger = logging.getLogger("practicego.runtimes")


class RuntimeDetector:
    """Discovers, validates, and reports on required execution runtimes on macOS."""

    _cached_java: Optional[Tuple[str, str]] = None  # (java_path, javac_path)
    _cached_node: Optional[str] = None

    @classmethod
    def resolve_java(cls, force_refresh: bool = False) -> Tuple[Optional[str], Optional[str], Optional[str]]:
        """
        Locates validated java and javac executables.
        Returns (java_path, javac_path, version_string).
        """
        if not force_refresh and cls._cached_java:
            j_bin, jc_bin = cls._cached_java
            if os.path.exists(j_bin) and os.path.exists(jc_bin):
                return j_bin, jc_bin, "cached"

        candidate_roots: list[str] = []

        # 1. Check JAVA_HOME environment variable
        env_home = os.getenv("JAVA_HOME")
        if env_home:
            candidate_roots.append(env_home)

        # 2. Query macOS /usr/libexec/java_home
        if os.path.exists("/usr/libexec/java_home"):
            try:
                res = subprocess.run(
                    ["/usr/libexec/java_home"],
                    capture_output=True,
                    text=True,
                    timeout=2
                )
                if res.returncode == 0 and res.stdout.strip():
                    candidate_roots.append(res.stdout.strip())
            except Exception:
                pass

        # 3. Known Apple Silicon Homebrew & system paths
        candidate_roots.extend([
            "/opt/homebrew/opt/openjdk@21",
            "/opt/homebrew/opt/openjdk",
            "/opt/homebrew",
            "/usr/local/opt/openjdk@21",
            "/usr/local",
            "/Library/Java/JavaVirtualMachines/openjdk-21.jdk/Contents/Home",
            "/Library/Java/JavaVirtualMachines/temurin-21.jdk/Contents/Home"
        ])

        # Find wildcard JVMs
        jvm_wildcards = glob.glob("/Library/Java/JavaVirtualMachines/*/Contents/Home")
        candidate_roots.extend(jvm_wildcards)

        # Explicit binary candidate locations
        java_binaries: list[str] = []
        javac_binaries: list[str] = []

        for root in candidate_roots:
            p_java = os.path.join(root, "bin", "java")
            p_javac = os.path.join(root, "bin", "javac")
            if os.path.exists(p_java) and os.access(p_java, os.X_OK):
                java_binaries.append(p_java)
            if os.path.exists(p_javac) and os.access(p_javac, os.X_OK):
                javac_binaries.append(p_javac)

        # System fallbacks
        for sys_path in ["/usr/bin/java", "/opt/homebrew/bin/java", "/usr/local/bin/java"]:
            if os.path.exists(sys_path) and os.access(sys_path, os.X_OK):
                java_binaries.append(sys_path)

        for sys_path in ["/usr/bin/javac", "/opt/homebrew/bin/javac", "/usr/local/bin/javac"]:
            if os.path.exists(sys_path) and os.access(sys_path, os.X_OK):
                javac_binaries.append(sys_path)

        # Fallback to shutil.which
        which_java = shutil.which("java")
        if which_java:
            java_binaries.append(which_java)
        which_javac = shutil.which("javac")
        if which_javac:
            javac_binaries.append(which_javac)

        chosen_java: Optional[str] = None
        chosen_javac: Optional[str] = None
        java_version: Optional[str] = None

        # Validate java executable
        for j in java_binaries:
            try:
                test = subprocess.run([j, "-version"], capture_output=True, text=True, timeout=3)
                output = (test.stderr or test.stdout or "").strip()
                if test.returncode == 0 or "version" in output.lower():
                    chosen_java = j
                    # First line usually holds version
                    java_version = output.splitlines()[0] if output else "Java detected"
                    break
            except Exception:
                continue

        # Validate javac executable
        for jc in javac_binaries:
            try:
                test = subprocess.run([jc, "-version"], capture_output=True, text=True, timeout=3)
                output = (test.stdout or test.stderr or "").strip()
                if test.returncode == 0 or "javac" in output.lower():
                    chosen_javac = jc
                    break
            except Exception:
                continue

        if chosen_java and chosen_javac:
            cls._cached_java = (chosen_java, chosen_javac)
            logger.info("Resolved Java runtime: %s (javac: %s, %s)", chosen_java, chosen_javac, java_version)
            return chosen_java, chosen_javac, java_version

        logger.warning("Failed to locate complete Java JDK (java: %s, javac: %s)", chosen_java, chosen_javac)
        return chosen_java, chosen_javac, java_version

    @classmethod
    def resolve_node(cls, force_refresh: bool = False) -> Tuple[Optional[str], Optional[str]]:
        """
        Locates validated node executable.
        Returns (node_path, version_string).
        """
        if not force_refresh and cls._cached_node and os.path.exists(cls._cached_node):
            return cls._cached_node, "cached"

        candidates = [
            "/opt/homebrew/bin/node",
            "/usr/local/bin/node",
            os.path.expanduser("~/.nvm/versions/node/current/bin/node"),
            "/usr/bin/node"
        ]

        # Check nvm wildcards
        nvm_wildcards = sorted(glob.glob(os.path.expanduser("~/.nvm/versions/node/*/bin/node")), reverse=True)
        candidates.extend(nvm_wildcards)

        which_node = shutil.which("node")
        if which_node:
            candidates.append(which_node)

        for n in candidates:
            if os.path.exists(n) and os.access(n, os.X_OK):
                try:
                    test = subprocess.run([n, "-v"], capture_output=True, text=True, timeout=2)
                    if test.returncode == 0 and test.stdout.startswith("v"):
                        cls._cached_node = n
                        version = test.stdout.strip()
                        logger.info("Resolved Node.js runtime: %s (%s)", n, version)
                        return n, version
                except Exception:
                    continue

        logger.warning("Node.js runtime not found in candidate paths.")
        return None, None

    @classmethod
    def get_diagnostics(cls) -> Dict[str, Any]:
        """Provides human-readable diagnostics for application health and UI settings."""
        java_bin, javac_bin, java_ver = cls.resolve_java()
        node_bin, node_ver = cls.resolve_node()

        java_ok = bool(java_bin and javac_bin)
        node_ok = bool(node_bin)

        return {
            "java": {
                "available": java_ok,
                "java_path": java_bin,
                "javac_path": javac_bin,
                "version": java_ver,
                "setup_guide": (
                    "OpenJDK 21 is required for IPS Java practice. Install via Homebrew: `brew install openjdk@21`."
                    if not java_ok else "Ready for IPS Java practice."
                )
            },
            "javascript": {
                "available": node_ok,
                "node_path": node_bin,
                "version": node_ver,
                "setup_guide": (
                    "Node.js runtime is required for Web Development practice. Install via Homebrew: `brew install node`."
                    if not node_ok else "Ready for Web Development practice."
                )
            },
            "ready_for_practice": java_ok and node_ok
        }

