import logging
from typing import Any
from app.database.connection import Database

logger = logging.getLogger("practicego.documents_repo")

class DocumentsRepository:
    """
    Repository for querying and retrieving academic study material document metadata
    and chunk records from SQLite.
    """
    def __init__(self, db: Database):
        self.db = db

    def get_all(self, subject_id: str | None = None) -> list[dict[str, Any]]:
        """
        Lists all document records, optionally filtered by subject_id.
        Excludes the large extracted_text and internal file_path columns for privacy and query performance.
        Ordered by created_at DESC.
        """
        conn = self.db.get_connection()
        query = (
            "SELECT id, subject_id, filename, mime_type, "
            "file_size_bytes, page_count, ocr_engine_used, created_at "
            "FROM documents"
        )
        params: list[Any] = []
        if subject_id:
            query += " WHERE subject_id = ?"
            params.append(subject_id)
        query += " ORDER BY created_at DESC;"

        cursor = conn.execute(query, params)
        rows = cursor.fetchall()
        return [dict(row) for row in rows]

    def get_by_id(
        self,
        document_id: str,
        include_chunks: bool = False,
        include_file_path: bool = False
    ) -> dict[str, Any] | None:
        """
        Retrieves a single document by its full primary key ID.
        If include_chunks is True, attaches the sorted document_chunks list.
        If include_file_path is False (default), internal file_path is omitted for privacy.
        """
        conn = self.db.get_connection()
        cursor = conn.execute(
            "SELECT id, subject_id, filename, file_path, mime_type, "
            "file_size_bytes, page_count, ocr_engine_used, extracted_text, created_at "
            "FROM documents WHERE id = ?;",
            (document_id,)
        )
        row = cursor.fetchone()
        if not row:
            return None

        doc = dict(row)
        if not include_file_path:
            doc.pop("file_path", None)
        if include_chunks:
            doc["chunks"] = self.get_chunks(document_id)
        return doc

    def get_chunks(self, document_id: str) -> list[dict[str, Any]]:
        """
        Retrieves all chunk records for a document, ordered sequentially by chunk_index.
        """
        conn = self.db.get_connection()
        cursor = conn.execute(
            "SELECT id, document_id, chunk_index, page_number, content, token_count, created_at "
            "FROM document_chunks WHERE document_id = ? ORDER BY chunk_index ASC;",
            (document_id,)
        )
        rows = cursor.fetchall()
        return [dict(row) for row in rows]

    def count(self, subject_id: str | None = None) -> int:
        """
        Returns the count of ingested documents, optionally filtered by subject_id.
        """
        conn = self.db.get_connection()
        query = "SELECT COUNT(*) FROM documents"
        params: list[Any] = []
        if subject_id:
            query += " WHERE subject_id = ?"
            params.append(subject_id)
        cursor = conn.execute(query, params)
        return cursor.fetchone()[0]

