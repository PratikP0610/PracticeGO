import logging
from pathlib import Path
from typing import Dict, Any, Optional

from app.database.connection import Database, db as default_db
from app.database.repositories.documents import DocumentsRepository
from app.services.material import material_service
from app.services.vision_ocr import VisionOCRService
from app.services.ocr_persistence import OCRPersistenceService
from app.services.ocr_review_service import ocr_review_service
from app.services.syllabus_parser import syllabus_parsing_engine
from app.services.topic_approval import TopicApprovalService

logger = logging.getLogger("practicego.material_pipeline")

class MaterialPipelineCoordinator:
    """
    Coordinates the complete 12-step academic material intelligence pipeline:
    1. Material upload or text ingestion
    2. Document identification & deduplication
    3. Page rendering and analysis
    4. Native OCR execution
    5. Region classification
    6. Content-specific recognition handling
    7. OCR persistence
    8. Student review and correction
    9. Grounded syllabus extraction
    10. Topic and subtopic review
    11. Student approval
    12. Academic knowledge becomes available to subsequent workflows.
    """

    def __init__(self, database: Database = default_db):
        self.db = database
        self.docs_repo = DocumentsRepository(database)
        self.ocr_service = VisionOCRService()
        self.ocr_persistence = OCRPersistenceService(database)
        self.ocr_review = ocr_review_service
        self.syllabus_parser = syllabus_parsing_engine
        self.topic_approval = TopicApprovalService(database)

    def process_document_ocr_pipeline(
        self,
        document_id: str,
        dpi: int = 200,
        recognition_level: str = "accurate",
        force: bool = False
    ) -> Dict[str, Any]:
        """
        Executes steps 3 through 7 of the pipeline:
        - Loads PDF
        - Re-OCR Prevention: checks for existing completed OCR run if force=False
        - Runs native OCR and region classification if needed
        - Persists runs, pages, lines, and regions atomically
        """
        doc = self.docs_repo.get_by_id(document_id)
        if not doc:
            raise ValueError(f"Document '{document_id}' not found.")

        file_path = Path(doc["file_path"])
        if not file_path.exists():
            raise FileNotFoundError(f"Underlying file for document '{document_id}' not found.")

        doc_sha = doc.get("sha256") or document_id.split("_")[-1]

        # Re-OCR Prevention: Reuse existing run if source SHA-256 matches
        if not force:
            existing_runs = self.ocr_persistence.get_runs_for_document(document_id)
            for er in existing_runs:
                rec_sha = er.get("source_document_sha256") or er.get("recorded_sha256")
                if rec_sha == doc_sha:
                    logger.info("Pipeline: Re-OCR prevention hit: Reusing existing run %s for doc %s", er["id"], document_id)
                    run_detail = self.ocr_persistence.get_run_detail(er["id"], include_pages=False)
                    review_summary = self.ocr_review.get_document_review_summary(document_id)
                    return {
                        "document_id": document_id,
                        "ocr_run_id": er["id"],
                        "total_pages": run_detail["total_pages"],
                        "total_lines": run_detail["total_lines"],
                        "review_summary": review_summary,
                        "cached": True
                    }

        logger.info("Pipeline Step 3-6: Executing OCR and Region Classification on %s", document_id)
        ocr_result = self.ocr_service.recognize_document(
            file_path=file_path,
            dpi=dpi,
            recognition_level=recognition_level
        )

        doc_sha = doc.get("sha256") or document_id.split("_")[-1]
        logger.info("Pipeline Step 7: Persisting OCR and Region Records for %s", document_id)
        run_id = self.ocr_persistence.save_ocr_run(
            document_id=document_id,
            ocr_result=ocr_result,
            recorded_sha256=doc_sha
        )

        review_summary = self.ocr_review.get_document_review_summary(document_id)
        return {
            "document_id": document_id,
            "ocr_run_id": run_id,
            "total_pages": ocr_result.total_pages,
            "total_lines": ocr_result.total_lines,
            "review_summary": review_summary
        }

    def extract_grounded_syllabus(self, document_id: str) -> Dict[str, Any]:
        """
        Executes step 9 of the pipeline:
        - Extracts grounded syllabus using effective text (combining OCR + student corrections)
        - Enriches topics with duplicate detection against existing academic knowledge
        """
        doc = self.docs_repo.get_by_id(document_id, include_chunks=True)
        if not doc:
            raise ValueError(f"Document '{document_id}' not found.")

        effective_chunks = self.ocr_review.get_effective_chunks_for_document(document_id)
        if effective_chunks:
            doc["chunks"] = effective_chunks

        staged = self.syllabus_parser.parse_document(doc)
        staged["topics"] = self.topic_approval.enrich_staged_topics_with_duplicates(
            subject_id=staged["subject_id"],
            topics=staged.get("topics", [])
        )
        return staged

material_pipeline = MaterialPipelineCoordinator()
