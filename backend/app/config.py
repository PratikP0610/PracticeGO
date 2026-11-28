import os
from pathlib import Path
from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    app_name: str = "PracticeGO Backend"
    version: str = "1.0.0"
    debug: bool = False
    
    # Base application directory on macOS
    base_data_dir: Path = Path(os.getenv("PRACTICEGO_DATA_DIR") or os.path.expanduser("~/Library/Application Support/PracticeGO"))
    
    # Maximum migration version authorized for automatic application
    max_authorized_migration: int = int(os.getenv("PRACTICEGO_MAX_MIGRATION", "7"))
    
    # Configurable database path (defaults to official PRD location)
    db_path: Path | None = None
    
    # Configurable backup directory
    backup_dir: Path | None = None

    # Configurable materials directory
    materials_dir: Path | None = None

    # Server config
    host: str = "127.0.0.1"
    port: int = 8000

    # CORS (Strict loopback and local Tauri desktop origins)
    cors_origins: list[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "tauri://localhost",
        "http://tauri.localhost",
        "null"
    ]

    @property
    def resolved_db_path(self) -> Path:
        if self.db_path:
            return self.db_path
        env_path = os.getenv("PRACTICEGO_DB_PATH")
        if env_path:
            return Path(env_path)
        return self.base_data_dir / "practicego.sqlite"

    @property
    def resolved_backup_dir(self) -> Path:
        if self.backup_dir:
            return self.backup_dir
        env_path = os.getenv("PRACTICEGO_BACKUP_DIR")
        if env_path:
            return Path(env_path)
        return self.base_data_dir / "backups"

    @property
    def resolved_materials_dir(self) -> Path:
        if self.materials_dir:
            return self.materials_dir
        env_path = os.getenv("PRACTICEGO_MATERIALS_DIR")
        if env_path:
            return Path(env_path)
        return self.base_data_dir / "materials"

    def ensure_directories(self) -> None:
        """Ensure parent directories exist with strict user-only permissions (0700)."""
        db_parent = self.resolved_db_path.parent
        db_parent.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(db_parent, 0o700)
        except Exception:
            pass

        self.resolved_backup_dir.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.resolved_backup_dir, 0o700)
        except Exception:
            pass

        self.resolved_materials_dir.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.resolved_materials_dir, 0o700)
        except Exception:
            pass

settings = Settings()

