import json
import logging
import sqlite3
from pathlib import Path
from fastapi import APIRouter, UploadFile, File, Form, HTTPException, Query, Response, Request, status
from fastapi.responses import FileResponse
from app.database.connection import db
from app.database.repositories.documents import DocumentsRepository
from app.database.repositories.subjects import SubjectsRepository
from app.services.material import (
    material_service,
    MaterialValidationError,
    MaterialProcessingError,
    MaterialIntegrityError,
    ExtractionTimeoutError,
    MAX_FILE_SIZE_BYTES
)
from app.models.schemas import (
    DocumentResponse,
    DocumentDetailResponse,
    TextMaterialCreate,
    StagedTopicsResponse,
    DocumentHierarchyResponse,
    DocumentSubtopicItem,
    DocumentTopicItem,
    DocumentChapterGroup,
    DocumentUnitGroup
)
from app.services.ocr_persistence import OCRPersistenceService, OCRStorageUnavailableError
from app.schemas.ocr import (
    OCRRunSummaryResponse,
    OCRRunDetailResponse,
    OCRPageSummaryResponse,
    OCRPageDetailResponse,
    OCRDocumentReviewResponse,
    OCRPageReviewDetailResponse,
    OCRCorrectionRequest,
    OCRCorrectionResponse
)
from app.services.syllabus_parser import syllabus_parsing_engine
from app.services.vision_ocr import VisionOCRService, OCRError
from app.services.page_image_service import PageImageService, page_image_service, PageImageError, PageNotFoundError
from app.services.ocr_review_service import (
    OCRReviewService,
    ocr_review_service,
    OCRReviewError,
    OCRReviewNotFoundError,
    OCRReviewValidationError
)
from app.database.repositories.ocr_regions import OCRRegionsStorageUnavailableError

logger = logging.getLogger("practicego.materials_api")

HTTP_413_PAYLOAD_TOO_LARGE = getattr(status, "HTTP_413_CONTENT_TOO_LARGE", 413)
HTTP_422_UNPROCESSABLE = getattr(status, "HTTP_422_UNPROCESSABLE_CONTENT", 422)

router = APIRouter(prefix="/materials", tags=["Materials & Ingestion"])

@router.post("/upload", response_model=DocumentResponse)
async def upload_material(
    response: Response,
    request: Request,
    file: UploadFile = File(..., description="PDF, TXT, or MD academic study material file"),
    subject_id: str = Form(..., description="Subject ID to associate the material with")
):
    """
    Uploads academic study material (searchable PDF, TXT, or MD notes):
    1. Validates subject existence and file format / size.
    2. Extracts text page-by-page in an isolated spawn process with 15s deadline.
    3. Enforces full 64-char SHA-256 deduplication and subject isolation.
    4. Persists document metadata and sequential chunks to SQLite.
    5. Returns 201 Created for new documents, 200 OK for duplicate detections.
    """
    clean_subject = subject_id.strip()
    if not clean_subject:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Subject ID cannot be empty."
        )

    # Validate subject exists
    subjects_repo = SubjectsRepository(db)
    if not subjects_repo.get_by_id(clean_subject):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Subject '{clean_subject}' does not exist."
        )

    filename = file.filename or ""
    if not filename.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file must have a valid filename."
        )

    try:
        content = await file.read()
    except Exception as e:
        logger.error("Error reading uploaded file %s: %s", filename, e)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Failed to read uploaded file payload: {e}"
        )

    if len(content) > MAX_FILE_SIZE_BYTES:
        raise HTTPException(
            status_code=HTTP_413_PAYLOAD_TOO_LARGE,
            detail=f"File size exceeds maximum 25 MB limit ({len(content)} > {MAX_FILE_SIZE_BYTES} bytes)."
        )

    try:
        result = material_service.store_material(
            content=content,
            filename=filename,
            subject_id=clean_subject,
            db=db
        )
    except MaterialValidationError as e:
        logger.warning("Material validation failed for '%s' (subject=%s): %s", filename, clean_subject, e)
        if "25 MB" in str(e):
            raise HTTPException(status_code=HTTP_413_PAYLOAD_TOO_LARGE, detail=str(e))
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except ExtractionTimeoutError as e:
        logger.error("Material extraction timed out for '%s' (subject=%s): %s", filename, clean_subject, e)
        raise HTTPException(status_code=status.HTTP_408_REQUEST_TIMEOUT, detail=str(e))
    except MaterialProcessingError as e:
        logger.error("Material processing failed for '%s' (subject=%s): %s", filename, clean_subject, e)
        raise HTTPException(status_code=HTTP_422_UNPROCESSABLE, detail=str(e))
    except MaterialIntegrityError as e:
        logger.error("Material integrity error for '%s' (subject=%s): %s", filename, clean_subject, e)
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))
    except sqlite3.IntegrityError as e:
        logger.error("SQLite integrity constraint violation on material '%s': %s", filename, e)
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Database integrity conflict: {e}")
    except Exception as e:
        logger.error("Unexpected error ingesting material '%s': %s", filename, e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An unexpected error occurred while processing the study material."
        )

    client_ip = request.client.host if request.client else "unknown"
    logger.info(
        "AUDIT: Material uploaded: doc_id=%s, subject_id=%s, filename=%s, status=%s, size=%d bytes, client=%s",
        result["document"]["id"],
        clean_subject,
        result["document"]["filename"],
        result["status"],
        result["document"]["file_size_bytes"],
        client_ip
    )

    if result.get("status") == "created":
        response.status_code = status.HTTP_201_CREATED
    else:
        response.status_code = status.HTTP_200_OK

    doc_data = dict(result["document"])
    doc_data.pop("file_path", None)
    doc_data["is_duplicate"] = result.get("is_duplicate", False)
    doc_data["status"] = result.get("status", "created")
    return doc_data

@router.post("/text", response_model=DocumentResponse)
async def ingest_text_material(
    payload: TextMaterialCreate,
    response: Response,
    request: Request
):
    """
    Ingests plain text or markdown lecture notes:
    1. Validates subject existence and non-empty content.
    2. Packages as a UTF-8 text document with chunk generation.
    3. Enforces full 64-char SHA-256 deduplication and subject isolation.
    4. Returns 201 Created for new text documents, 200 OK for duplicate content.
    """
    clean_subject = payload.subject_id.strip()
    if not clean_subject:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Subject ID cannot be empty."
        )

    # Validate subject exists
    subjects_repo = SubjectsRepository(db)
    if not subjects_repo.get_by_id(clean_subject):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Subject '{clean_subject}' does not exist."
        )

    clean_title = payload.title.strip()
    if not clean_title:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Document title cannot be empty."
        )

    clean_text = payload.text_content.strip()
    if not clean_text:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Text content cannot be empty."
        )

    # Determine filename format
    lower_title = clean_title.lower()
    if lower_title.endswith(".txt") or lower_title.endswith(".md"):
        filename = clean_title
    else:
        filename = f"{clean_title}.txt"

    content_bytes = payload.text_content.encode("utf-8")

    try:
        result = material_service.store_material(
            content=content_bytes,
            filename=filename,
            subject_id=clean_subject,
            db=db
        )
    except MaterialValidationError as e:
        logger.warning("Text material validation failed for '%s' (subject=%s): %s", filename, clean_subject, e)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except MaterialIntegrityError as e:
        logger.error("Text material integrity conflict for '%s' (subject=%s): %s", filename, clean_subject, e)
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))
    except sqlite3.IntegrityError as e:
        logger.error("SQLite integrity constraint violation on text material '%s': %s", filename, e)
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Database integrity conflict: {e}")
    except Exception as e:
        logger.error("Unexpected error ingesting text material '%s': %s", filename, e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An unexpected error occurred while ingesting the text material."
        )

    client_ip = request.client.host if request.client else "unknown"
    logger.info(
        "AUDIT: Text material ingested: doc_id=%s, subject_id=%s, filename=%s, status=%s, size=%d bytes, client=%s",
        result["document"]["id"],
        clean_subject,
        result["document"]["filename"],
        result["status"],
        result["document"]["file_size_bytes"],
        client_ip
    )

    if result.get("status") == "created":
        response.status_code = status.HTTP_201_CREATED
    else:
        response.status_code = status.HTTP_200_OK

    doc_data = dict(result["document"])
    doc_data.pop("file_path", None)
    doc_data["is_duplicate"] = result.get("is_duplicate", False)
    doc_data["status"] = result.get("status", "created")
    return doc_data

@router.get("", response_model=list[DocumentResponse])
def list_materials(
    subject_id: str | None = Query(None, description="Optional subject ID to filter materials")
):
    """
    Lists all ingested study materials, optionally filtered by subject_id.
    Returns metadata list without large extracted_text payloads for rapid browsing.
    """
    if subject_id:
        clean_subject = subject_id.strip()
        subjects_repo = SubjectsRepository(db)
        if not subjects_repo.get_by_id(clean_subject):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Subject '{clean_subject}' does not exist."
            )
        subject_filter = clean_subject
    else:
        subject_filter = None

    repo = DocumentsRepository(db)
    return repo.get_all(subject_id=subject_filter)

@router.get("/ocr-runs/{run_id}", response_model=OCRRunDetailResponse)
def get_ocr_run_detail(run_id: str):
    """
    Retrieves detailed metadata for a specific OCR run along with its page summaries.
    Excludes internal filesystem paths.
    """
    clean_run_id = run_id.strip()
    ocr_svc = OCRPersistenceService(database=db)
    try:
        run = ocr_svc.get_run_detail(clean_run_id, include_pages=True)
    except OCRStorageUnavailableError as e:
        logger.warning("OCR storage accessed before migration 005 applied: %s", e)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="OCR storage is not available. Required database migration 005 has not been applied."
        )

    if not run:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"OCR run '{clean_run_id}' not found."
        )
    return run

@router.get("/ocr-runs/{run_id}/pages/{page_number}", response_model=OCRPageDetailResponse)
def get_ocr_page_detail(run_id: str, page_number: int):
    """
    Retrieves full recognition data for an individual page in an OCR run,
    including recognized lines, confidence values, and lower-left bounding boxes.
    Excludes internal filesystem paths.
    """
    clean_run_id = run_id.strip()
    if page_number < 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Page number must be greater than or equal to 1."
        )
    ocr_svc = OCRPersistenceService(database=db)
    try:
        page = ocr_svc.get_page_detail(clean_run_id, page_number, include_lines=True)
    except OCRStorageUnavailableError as e:
        logger.warning("OCR storage accessed before migration 005 applied: %s", e)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="OCR storage is not available. Required database migration 005 has not been applied."
        )

    if not page:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Page {page_number} for OCR run '{clean_run_id}' not found."
        )
    return page

@router.get("/{document_id}/ocr-runs", response_model=list[OCRRunSummaryResponse])
def get_document_ocr_runs(document_id: str):
    """
    Retrieves all OCR processing runs for a given study material document,
    ordered chronologically with newest first.
    Excludes internal filesystem paths.
    """
    clean_id = document_id.strip()
    repo = DocumentsRepository(db)
    if not repo.get_by_id(clean_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Study material document '{clean_id}' not found."
        )
    ocr_svc = OCRPersistenceService(database=db)
    try:
        return ocr_svc.get_runs_for_document(clean_id)
    except OCRStorageUnavailableError as e:
        logger.warning("OCR storage accessed before migration 005 applied: %s", e)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="OCR storage is not available. Required database migration 005 has not been applied."
        )

@router.get("/{document_id}", response_model=DocumentDetailResponse)
def get_material(document_id: str):
    """
    Retrieves full study material details for a document, including:
    - Metadata and canonical file path
    - Full extracted text
    - All sequentially sorted document chunks and page numbers
    """
    clean_id = document_id.strip()
    repo = DocumentsRepository(db)
    doc = repo.get_by_id(clean_id, include_chunks=True)
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Study material document '{clean_id}' not found."
        )
    return doc

@router.get("/{document_id}/hierarchy", response_model=DocumentHierarchyResponse)
def get_document_hierarchy(document_id: str):
    """
    Returns the student-approved academic hierarchy grounded specifically in this document.
    Enforces document isolation: only topics linked to document_id are returned.
    Guarantees strict hierarchical ordering: PDF Document -> Unit -> Chapter -> Topic -> Subtopic.
    """
    clean_id = document_id.strip()
    docs_repo = DocumentsRepository(db)
    doc = docs_repo.get_by_id(clean_id)
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Study material document '{clean_id}' not found."
        )

    conn = db.get_connection()

    # 1. Fetch topics linked to this document
    query = """
        SELECT t.id, t.subject_id, t.title, t.unit_title, t.chapter_title, t.description,
               t.learning_status, t.sort_order, dtl.relevance_score, dtl.source_pages, dtl.source_snippet
        FROM document_topic_links dtl
        JOIN topics t ON dtl.topic_id = t.id
        WHERE dtl.document_id = ?
        ORDER BY t.sort_order ASC, t.id ASC;
    """
    rows = conn.execute(query, (clean_id,)).fetchall()

    topic_items = []
    total_subtopics = 0

    for r in rows:
        t_dict = dict(r)
        tid = t_dict["id"]

        src_pages = []
        raw_pages = t_dict.get("source_pages")
        if raw_pages:
            try:
                src_pages = json.loads(raw_pages) if isinstance(raw_pages, str) else list(raw_pages)
            except Exception:
                src_pages = []

        sub_query = """
            SELECT s.id, s.topic_id, s.title, s.learning_status, s.sort_order, dsl.source_page
            FROM subtopics s
            LEFT JOIN document_subtopic_links dsl ON s.id = dsl.subtopic_id AND dsl.document_id = ?
            WHERE s.topic_id = ?
            ORDER BY s.sort_order ASC;
        """
        sub_rows = conn.execute(sub_query, (clean_id, tid)).fetchall()
        subtopics = []
        for sr in sub_rows:
            s_dict = dict(sr)
            subtopics.append(DocumentSubtopicItem(
                id=s_dict["id"],
                topic_id=s_dict["topic_id"],
                title=s_dict["title"],
                learning_status=s_dict["learning_status"],
                sort_order=s_dict["sort_order"],
                source_page=s_dict.get("source_page")
            ))
        total_subtopics += len(subtopics)

        topic_items.append(DocumentTopicItem(
            id=tid,
            subject_id=t_dict["subject_id"],
            title=t_dict["title"],
            unit_title=t_dict.get("unit_title"),
            chapter_title=t_dict.get("chapter_title"),
            description=t_dict.get("description"),
            learning_status=t_dict["learning_status"],
            sort_order=t_dict["sort_order"],
            relevance_score=t_dict.get("relevance_score"),
            source_pages=src_pages,
            source_snippet=t_dict.get("source_snippet"),
            subtopics=subtopics
        ))

    # 2. Group into Units -> Chapters -> Topics
    units_map = {}
    for item in topic_items:
        u_name = item.unit_title.strip() if item.unit_title and item.unit_title.strip() else "General Unit"
        c_name = item.chapter_title.strip() if item.chapter_title and item.chapter_title.strip() else "Core Content"

        if u_name not in units_map:
            units_map[u_name] = {}
        if c_name not in units_map[u_name]:
            units_map[u_name][c_name] = []
        units_map[u_name][c_name].append(item)

    unit_groups = []
    for u_title, chaps in units_map.items():
        chapter_groups = []
        for c_title, tops in chaps.items():
            chapter_groups.append(DocumentChapterGroup(
                chapter_title=c_title,
                topics=tops
            ))
        unit_groups.append(DocumentUnitGroup(
            unit_title=u_title,
            chapters=chapter_groups
        ))

    return DocumentHierarchyResponse(
        document_id=clean_id,
        filename=doc["filename"],
        subject_id=doc["subject_id"],
        page_count=doc.get("page_count", 0),
        created_at=doc["created_at"],
        total_topics=len(topic_items),
        total_subtopics=total_subtopics,
        units=unit_groups
    )

@router.post("/{document_id}/run-ocr", response_model=OCRRunSummaryResponse)
def run_document_ocr(
    document_id: str,
    request: Request,
    dpi: int = Query(200, ge=72, le=400, description="Rendering resolution in DPI"),
    recognition_level: str = Query("accurate", pattern="^(accurate|fast)$", description="Vision recognition mode"),
    force: bool = Query(False, description="Force re-running OCR even if valid cached results exist")
):
    """
    Executes native Apple Vision OCR and academic region classification on a PDF document:
    1. Loads canonical document and enforces SHA-256 integrity.
    2. Re-OCR Prevention: reuses valid completed run if recorded_sha256 matches and force=False.
    3. Invokes bounded native helper binary sequentially if needed.
    4. Persists runs, pages, lines, and regions atomically in SQLite.
    5. Returns summary record.
    """
    clean_id = document_id.strip()
    repo = DocumentsRepository(db)
    doc = repo.get_by_id(clean_id, include_file_path=True)
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Study material document '{clean_id}' not found."
        )

    file_path = Path(doc["file_path"])
    if not file_path.exists() or not file_path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Underlying document file for '{clean_id}' does not exist on disk."
        )

    if not doc.get("filename", "").lower().endswith(".pdf"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Native OCR processing is only supported for PDF study materials."
        )

    doc_sha = doc.get("sha256") or clean_id.split("_")[-1]
    ocr_persist = OCRPersistenceService(database=db)

    # Re-OCR Prevention: Do not re-run OCR if valid existing run matches source content hash
    if not force:
        try:
            existing_runs = ocr_persist.get_runs_for_document(clean_id)
            for er in existing_runs:
                rec_sha = er.get("source_document_sha256") or er.get("recorded_sha256")
                if rec_sha == doc_sha:
                    logger.info("AUDIT: Re-OCR prevention hit: Reusing existing run %s for doc %s (sha256=%s)", er["id"], clean_id, doc_sha)
                    return ocr_persist.get_run_detail(er["id"], include_pages=False)
        except OCRStorageUnavailableError as e:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="OCR storage is not available. Required database migration 005 has not been applied."
            )
        except Exception as e:
            logger.warning("Could not check existing OCR cache for doc %s: %s", clean_id, e)

    ocr_service = VisionOCRService()
    try:
        ocr_result = ocr_service.recognize_document(
            file_path=file_path,
            dpi=dpi,
            recognition_level=recognition_level
        )
    except OCRError as e:
        logger.error("Vision OCR execution failed for doc %s: %s", clean_id, e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"OCR execution failed: {e}"
        )

    try:
        run_id = ocr_persist.save_ocr_run(
            document_id=clean_id,
            ocr_result=ocr_result,
            recorded_sha256=doc_sha
        )
    except OCRStorageUnavailableError as e:
        logger.warning("OCR storage accessed before migration 005 applied: %s", e)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="OCR storage is not available. Required database migration 005 has not been applied."
        )
    except Exception as e:
        logger.error("Failed to persist OCR run for doc %s: %s", clean_id, e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to persist OCR recognition output: {e}"
        )

    run_detail = ocr_persist.get_run_detail(run_id, include_pages=False)
    client_ip = request.client.host if request.client else "unknown"
    logger.info("AUDIT: Executed native OCR on doc %s (run_id=%s, client=%s)", clean_id, run_id, client_ip)
    return run_detail

@router.get("/{document_id}/review", response_model=OCRDocumentReviewResponse)
def get_document_review(document_id: str):
    """
    Retrieves document review overview, including OCR status, page thumbnails,
    and student review progress.
    """
    clean_id = document_id.strip()
    review_svc = OCRReviewService(database=db)
    try:
        return review_svc.get_document_review_summary(clean_id)
    except OCRStorageUnavailableError as e:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(e))
    except OCRReviewNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except Exception as e:
        logger.error("Error retrieving review for doc %s: %s", clean_id, e, exc_info=True)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))

@router.get("/{document_id}/pages/{page_number}/review", response_model=OCRPageReviewDetailResponse)
def get_page_review(document_id: str, page_number: int):
    """
    Retrieves detailed page review data:
    - Interactive region bounding boxes
    - Academic classifications & uncertainty alerts
    - Raw OCR vs student-confirmed effective text
    - Specialized analysis (Code, Math, Diagrams, Handwriting)
    """
    clean_id = document_id.strip()
    if page_number < 1:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Page number must be >= 1.")
    review_svc = OCRReviewService(database=db)
    try:
        return review_svc.get_page_review_detail(clean_id, page_number)
    except OCRStorageUnavailableError as e:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(e))
    except OCRReviewNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except Exception as e:
        logger.error("Error retrieving page review for doc %s p%d: %s", clean_id, page_number, e, exc_info=True)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))

@router.get("/{document_id}/pages/{page_number}/image")
def get_page_image(document_id: str, page_number: int, dpi: int = Query(150, ge=72, le=300)):
    """
    Renders an individual page to PNG on-demand with bounded on-disk caching.
    """
    clean_id = document_id.strip()
    page_svc = PageImageService(database=db)
    try:
        img_path = page_svc.render_page(clean_id, page_number, dpi=dpi)
        return FileResponse(str(img_path), media_type="image/png")
    except DocumentNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except PageImageError as e:
        logger.error("Page image render failed for doc %s p%d: %s", clean_id, page_number, e)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))

@router.get("/{document_id}/pages/{page_number}/regions/{region_index}/crop")
def get_region_crop(document_id: str, page_number: int, region_index: int, dpi: int = Query(150, ge=72, le=300)):
    """
    Crops and renders a specific region bounding box to PNG on-demand.
    """
    clean_id = document_id.strip()
    review_svc = OCRReviewService(database=db)
    page_svc = PageImageService(database=db)
    try:
        page_detail = review_svc.get_page_review_detail(clean_id, page_number)
        matching_regions = [r for r in page_detail.get("regions", []) if r.get("region_index") == region_index]
        if not matching_regions:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Region {region_index} not found on page {page_number}.")
        r = matching_regions[0]
        box = (r["box_x"], r["box_y"], r["box_width"], r["box_height"])
        crop_path = page_svc.crop_region(clean_id, page_number, box, dpi=dpi)
        return FileResponse(str(crop_path), media_type="image/png")
    except HTTPException:
        raise
    except DocumentNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except Exception as e:
        logger.error("Region crop failed for doc %s p%d r%d: %s", clean_id, page_number, region_index, e)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))

@router.post("/{document_id}/regions/{region_id}/correct", response_model=OCRCorrectionResponse)
def record_region_correction(
    document_id: str,
    region_id: str,
    payload: OCRCorrectionRequest,
    request: Request
):
    """
    Records a student review or correction action on an academic region:
    - 'accept': Confirms recognition output
    - 'edit': Confirms student-corrected replacement text
    - 'mark_unreadable': Flags region as degraded/unreadable
    - 'mark_incorrect_classification': Corrects content type label
    Preserves raw machine OCR history untouched.
    """
    clean_id = document_id.strip()
    clean_reg = region_id.strip()
    review_svc = OCRReviewService(database=db)
    try:
        correction = review_svc.record_correction(
            document_id=clean_id,
            region_id=clean_reg,
            action=payload.action,
            corrected_text=payload.corrected_text,
            corrected_classification=payload.corrected_classification,
            notes=payload.notes
        )
        client_ip = request.client.host if request.client else "unknown"
        logger.info("AUDIT: Recorded student correction on doc %s reg %s (action=%s, client=%s)", clean_id, clean_reg, payload.action, client_ip)
        return correction
    except OCRRegionsStorageUnavailableError as e:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(e))
    except OCRReviewNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except OCRReviewValidationError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except Exception as e:
        logger.error("Error recording correction on doc %s reg %s: %s", clean_id, clean_reg, e, exc_info=True)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))

@router.get("/{document_id}/regions/{region_id}/history", response_model=list[OCRCorrectionResponse])
def get_region_correction_history(
    document_id: str,
    region_id: str
):
    """
    Retrieves full chronological audit history of corrections for an academic region.
    """
    clean_id = document_id.strip()
    clean_reg = region_id.strip()
    review_svc = OCRReviewService(database=db)
    try:
        return review_svc.get_region_history(clean_reg)
    except OCRRegionsStorageUnavailableError as e:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(e))
    except Exception as e:
        logger.error("Error retrieving correction history for reg %s: %s", clean_reg, e, exc_info=True)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))

@router.post("/{document_id}/extract-topics", response_model=StagedTopicsResponse)
def extract_document_topics(document_id: str, request: Request):
    """
    Parses document chunks and extracted text using the deterministic SyllabusParsingEngine:
    - Identifies units, chapters, topics, and subtopics.
    - If document has OCR runs or student corrections, incorporates effective text seamlessly.
    - Preserves exact source provenance (page numbers, chunk IDs, text snippets).
    - Detects explicit prerequisites only (zero sequential inference).
    - Collects unclassified/ambiguous content for transparent student review.
    - Returns StagedTopicsResponse for student staging (Stage 3.4 handles approval/persistence).
    """
    clean_id = document_id.strip()
    repo = DocumentsRepository(db)
    doc = repo.get_by_id(clean_id, include_chunks=True)
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Study material document '{clean_id}' not found."
        )

    # Check for effective OCR/review chunks if doc had no chunks or if OCR run exists
    try:
        review_svc = OCRReviewService(database=db)
        effective_chunks = review_svc.get_effective_chunks_for_document(clean_id)
        if effective_chunks:
            logger.info("Using %d effective OCR/review chunks for topic extraction on doc %s", len(effective_chunks), clean_id)
            doc["chunks"] = effective_chunks
    except Exception as e:
        logger.warning("Could not check effective OCR chunks for doc %s: %s", clean_id, e)

    parser = syllabus_parsing_engine
    result = parser.parse_document(doc)

    # Enrich with database duplicate detection
    from app.services.topic_approval import TopicApprovalService
    approval_svc = TopicApprovalService(database=db)
    result["topics"] = approval_svc.enrich_staged_topics_with_duplicates(
        subject_id=result["subject_id"],
        topics=result.get("topics", [])
    )

    client_ip = request.client.host if request.client else "unknown"
    logger.info(
        "AUDIT: Extracted %d candidate topics (%d subtopics) from document doc_id=%s (subject=%s, client=%s)",
        result["total_topics_found"],
        result["total_subtopics_found"],
        clean_id,
        result["subject_id"],
        client_ip
    )

    return result
