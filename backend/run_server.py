"""
Stand-alone entrypoint for PracticeGO Backend packaged application.
Used by PyInstaller to build the self-contained macOS binary (ARM64).
Handles:
- CLI argument parsing (--host, --port).
- Loopback enforcement (strictly 127.0.0.1).
- Port record writing to ~/.port with 0600 permissions.
- Safe termination on SIGTERM and SIGINT signals.
"""

import argparse
import logging
import multiprocessing as mp
import os
import signal
import sys
from pathlib import Path

# Add backend root to sys.path so app modules are resolvable
if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
    bundle_dir = Path(sys._MEIPASS)
    sys.path.insert(0, str(bundle_dir))
else:
    current_dir = Path(__file__).resolve().parent
    sys.path.insert(0, str(current_dir))

import uvicorn
from app.config import settings
from app.main import app

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("practicego.server")


def write_port_file(port: int) -> None:
    """Writes the active port number to a protected file in the Application Support directory."""
    settings.ensure_directories()
    port_file = settings.base_data_dir / ".port"
    try:
        fd = os.open(str(port_file), os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(str(port))
        os.chmod(port_file, 0o600)
        logger.info("Recorded server port %d to %s (0600 mode).", port, port_file)
    except Exception as e:
        logger.warning("Could not write port file: %s", e)


def cleanup_port_file() -> None:
    """Removes the port file on process exit."""
    port_file = settings.base_data_dir / ".port"
    try:
        if port_file.exists():
            port_file.unlink()
    except Exception:
        pass


def main():
    parser = argparse.ArgumentParser(description="PracticeGO Backend Standalone Server")
    parser.add_argument("--host", default="127.0.0.1", help="Host interface (must be loopback)")
    parser.add_argument("--port", type=int, default=8000, help="Port to listen on (default: 8000)")
    args = parser.parse_args()

    # Enforce loopback binding restriction
    if args.host not in ("127.0.0.1", "localhost"):
        logger.error("Forbidden host binding '%s'. PracticeGO strictly binds to 127.0.0.1.", args.host)
        sys.exit(1)

    settings.host = args.host
    settings.port = args.port
    write_port_file(args.port)

    # Register signal handlers for clean shutdown
    def handle_signal(sig, frame):
        logger.info("Received termination signal %s. Shutting down server...", sig)
        cleanup_port_file()
        sys.exit(0)

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    try:
        uvicorn.run(
            app,
            host=args.host,
            port=args.port,
            log_level="info",
            access_log=True,
            lifespan="on"
        )
    finally:
        cleanup_port_file()


if __name__ == "__main__":
    mp.freeze_support()
    main()

