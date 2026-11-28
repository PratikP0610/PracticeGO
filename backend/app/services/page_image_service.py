import hashlib
import json
import logging
import os
import subprocess
from pathlib import Path
from typing import Optional, Tuple
from app.config import settings
from app.database.connection import Database, db as default_db
from app.database.repositories.documents import DocumentsRepository

logger = logging.getLogger("practicego.page_image_service")

class PageImageError(Exception):
    pass

class PageNotFoundError(PageImageError):
    pass

class DocumentNotFoundError(PageImageError):
    pass

class PageImageService:
    """
    On-demand page rendering and region cropping service.
    Uses native practicego-vision binary to render single PDF pages to PNG
    with bounded on-disk LRU caching.
    """
    def __init__(self, database: Database = default_db):
        self.db = database
        self.cache_dir = Path(settings.base_data_dir) / "cache" / "page_renders"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.helper_path = Path(__file__).resolve().parent.parent.parent / "bin" / "practicego-vision"
        self._render_count = 0

    def _get_cache_key(self, doc_sha256: str, page_number: int, dpi: int, crop: Optional[str] = None) -> str:
        key_raw = f"{doc_sha256}_p{page_number}_dpi{dpi}"
        if crop:
            key_raw += f"_crop{crop}"
        return hashlib.sha256(key_raw.encode('utf-8')).hexdigest()

    def render_page(self, document_id: str, page_number: int, dpi: int = 150) -> Path:
        """
        Renders an individual page of a study material PDF to PNG.
        Returns the path to the cached PNG file.
        """
        return self._render(document_id=document_id, page_number=page_number, dpi=dpi, crop=None)

    def crop_region(self, document_id: str, page_number: int, box: Tuple[float, float, float, float], dpi: int = 150) -> Path:
        """
        Renders and crops a specific normalized lower-left bounding box [x, y, w, h] to PNG.
        Returns the path to the cached PNG file.
        """
        crop_str = f"{box[0]:.4f},{box[1]:.4f},{box[2]:.4f},{box[3]:.4f}"
        return self._render(document_id=document_id, page_number=page_number, dpi=dpi, crop=crop_str)

    def _render(self, document_id: str, page_number: int, dpi: int, crop: Optional[str]) -> Path:
        docs_repo = DocumentsRepository(self.db)
        doc = docs_repo.get_by_id(document_id, include_file_path=True)
        if not doc:
            raise DocumentNotFoundError(f"Document '{document_id}' not found.")

        doc_path = Path(doc["file_path"])
        if not doc_path.exists() or not doc_path.is_file():
            raise DocumentNotFoundError(f"Underlying document file for '{document_id}' does not exist on disk.")

        # Ensure canonical path within materials directory
        materials_dir = settings.resolved_materials_dir.resolve()
        resolved_doc_path = doc_path.resolve()
        if not str(resolved_doc_path).startswith(str(materials_dir)):
            raise PageImageError(f"Security violation: Material path escapes materials directory: {doc_path}")

        # Check cache
        doc_sha = doc.get("sha256") or doc["id"].split("_")[-1]
        cache_key = self._get_cache_key(doc_sha, page_number, dpi, crop)
        output_path = self.cache_dir / f"{cache_key}.png"
        if output_path.exists() and output_path.stat().st_size > 0:
            return output_path

        if not self.helper_path.exists():
            raise PageImageError(f"Native Vision helper binary missing at {self.helper_path}")

        # Build command
        cmd = [
            str(self.helper_path),
            str(resolved_doc_path),
            "--render-page", str(page_number),
            "--dpi", str(dpi),
            "--output-image", str(output_path)
        ]
        if crop:
            cmd.extend(["--crop", crop])

        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
            if res.returncode != 0:
                logger.error("Failed to render page image: %s", res.stderr)
                raise PageImageError(f"Rendering failed: {res.stderr.strip()}")
        except subprocess.TimeoutExpired:
            raise PageImageError(f"Rendering timed out for page {page_number}")

        if not output_path.exists() or output_path.stat().st_size == 0:
            raise PageImageError("Rendered image was not created by native helper.")

        self._render_count += 1
        if self._render_count % 10 == 0:
            self._prune_cache_if_needed()
        return output_path

    def _prune_cache_if_needed(self, max_bytes: int = 100 * 1024 * 1024):
        """Maintains cache below max_bytes (default 100 MB)."""
        try:
            files = list(self.cache_dir.glob("*.png"))
            total_size = sum(f.stat().st_size for f in files)
            if total_size > max_bytes:
                # Sort by modification time oldest first
                files.sort(key=lambda f: f.stat().st_mtime)
                for f in files:
                    total_size -= f.stat().st_size
                    f.unlink(missing_ok=True)
                    if total_size < max_bytes * 0.75:
                        break
        except Exception as e:
            logger.warning("Error pruning render cache: %s", e)

page_image_service = PageImageService()
