"""
macOS Seatbelt Sandbox Profile Generator for PracticeGO.
Enforces kernel-level Mandatory Access Control (MAC) via /usr/bin/sandbox-exec:
- Complete network denial (no IPv4/IPv6, no raw sockets, no loopback).
- Filesystem write denial outside the isolated ephemeral workspace directory.
- Filesystem read denial for host user files (/Users), credentials, and Keychains.
- Shell execution denial (/bin/sh, /bin/bash, /bin/zsh, curl, sudo).
"""

import os
from pathlib import Path


class SeatbeltSandbox:
    SANDBOX_EXEC_PATH = "/usr/bin/sandbox-exec"

    @classmethod
    def is_available(cls) -> bool:
        """Returns True if the macOS Seatbelt sandbox-exec utility is available."""
        return os.path.exists(cls.SANDBOX_EXEC_PATH) and os.access(cls.SANDBOX_EXEC_PATH, os.X_OK)

    @classmethod
    def generate_profile(cls, workspace_path: Path | str) -> str:
        """
        Generates a tailored Seatbelt Scheme profile strictly scoped to the workspace path.
        """
        canonical_ws = str(Path(workspace_path).resolve())

        profile = f"""(version 1)
(allow default)

;; 1. Network Boundary: Deny all network traffic (LAN, WAN, and Loopback)
(deny network*)

;; 2. Filesystem Write Boundary: Deny writes everywhere except ephemeral workspace and null sinks
(deny file-write*)
(allow file-write* (subpath "{canonical_ws}"))
(allow file-write* (literal "/dev/null"))
(allow file-write* (literal "/dev/zero"))

;; 3. Filesystem Read Boundary: Block host user home directory, keychain, and shadow databases
(deny file-read* (subpath "/Users"))
(allow file-read* (subpath "{canonical_ws}"))
(deny file-read* (subpath "/private/etc/master.passwd"))
(deny file-read* (subpath "/private/var/db"))

;; 4. Execution Boundary: Deny shells and network utility binaries from student child processes
(deny process-exec (subpath "/bin/sh"))
(deny process-exec (subpath "/bin/bash"))
(deny process-exec (subpath "/bin/zsh"))
(deny process-exec (subpath "/usr/bin/curl"))
(deny process-exec (subpath "/usr/bin/sudo"))
"""
        return profile

    @classmethod
    def wrap_command(cls, cmd: list[str], workspace_path: Path | str) -> list[str]:
        """
        Wraps a command with sandbox-exec and the tailored profile if available.
        If sandbox-exec is unavailable (e.g. non-macOS test runner), returns cmd as-is.
        """
        if not cls.is_available():
            return cmd
        profile = cls.generate_profile(workspace_path)
        return [cls.SANDBOX_EXEC_PATH, "-p", profile] + cmd

