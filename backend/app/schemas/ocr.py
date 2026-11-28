from pydantic import BaseModel, Field
from typing import Literal, Any

# ============================================================================
# PracticeGO — OCR Data Contract & Recognition Schema (Stage 3.5.3)
# ============================================================================

class OCRLineSchema(BaseModel):
    """
    Individual text line recognized by the native OCR engine.
    bounding_box format: [x, y, width, height] normalized in range [0.0, 1.0].
    Coordinate system: Standard Apple Vision lower-left origin (x=0, y=0 is bottom-left).
    """
    line_number: int = Field(..., description="1-based sequential line number on page")
    text: str = Field(..., description="Raw recognized text string without auto-correction")
    confidence: float = Field(..., ge=0.0, le=1.0, description="Model recognition confidence (not true accuracy)")
    bounding_box: list[float] = Field(..., min_length=4, max_length=4, description="[x, y, width, height] normalized lower-left")

class OCRPageResultSchema(BaseModel):
    """
    Recognition outcome for an individual document page.
    Status can be 'completed' (text detected), 'no_text' (blank/decorative), or 'error'.
    """
    page_number: int = Field(..., ge=1, description="1-based sequential page index in document order")
    width: float = Field(..., ge=0.0, description="Page width in typographic points")
    height: float = Field(..., ge=0.0, description="Page height in typographic points")
    status: Literal["completed", "no_text", "error"] = Field(..., description="Page-level recognition status")
    raw_text: str = Field(..., description="Raw text of all recognized lines joined by newline")
    line_count: int = Field(..., ge=0, description="Number of recognized lines")
    lines: list[OCRLineSchema] = Field(default_factory=list, description="Ordered text lines in reading order")
    render_time_ms: float = Field(..., ge=0.0, description="Page raster rendering latency in ms")
    recognize_time_ms: float = Field(..., ge=0.0, description="Neural text recognition latency in ms")
    total_page_time_ms: float = Field(..., ge=0.0, description="Total page processing duration in ms")
    mean_confidence: float = Field(..., ge=0.0, le=1.0, description="Average confidence across lines on page")
    error_message: str | None = Field(default=None, description="Error detail if status is 'error'")

class OCRDocumentResultSchema(BaseModel):
    """
    Complete document-level OCR recognition result contract.
    Contains engine provenance, execution metrics, and sequential per-page results.
    """
    engine: str = Field("AppleVision", description="OCR engine identifier")
    engine_version: str = Field(..., description="Engine version and backend framework info")
    os_version: str = Field(..., description="Host OS platform and kernel build")
    dpi: int = Field(200, description="Rendering resolution in dots per inch")
    uses_language_correction: bool = Field(True, description="Whether Vision lexicon disambiguation was enabled")
    recognition_level: str = Field("accurate", description="Vision recognition mode (accurate vs fast)")
    total_pages: int = Field(..., ge=1, description="Total pages in the PDF document")
    pages_with_text: int = Field(..., ge=0, description="Count of pages yielding at least one line of text")
    total_lines: int = Field(..., ge=0, description="Total recognized lines across the entire document")
    total_duration_ms: float = Field(..., ge=0.0, description="Total document processing duration in ms")
    peak_rss_bytes: int = Field(..., ge=0, description="Peak resident memory in bytes measured via task_info")
    page_level_failures: list[int] = Field(default_factory=list, description="List of 1-based page numbers that suffered non-fatal errors")
    pages: list[OCRPageResultSchema] = Field(..., description="Sequential list of all pages in exact document order")

# ============================================================================
# PracticeGO — OCR Persistence & Retrieval Schemas (Stage 3.5.4)
# ============================================================================

class OCRLineDetailResponse(BaseModel):
    """Detailed recognized line with confidence and bounding box coordinates."""
    id: str
    ocr_page_id: str
    line_number: int
    text: str
    confidence: float
    box_x: float
    box_y: float
    box_width: float
    box_height: float

class OCRPageSummaryResponse(BaseModel):
    """Summary of a single recognized page within an OCR run."""
    id: str
    ocr_run_id: str
    page_number: int
    width: float
    height: float
    status: Literal["completed", "no_text", "error"]
    raw_text: str
    line_count: int
    render_time_ms: float
    recognize_time_ms: float
    error_message: str | None = None

class OCRPageDetailResponse(OCRPageSummaryResponse):
    """Full detail of a recognized page including ordered lines and coordinates."""
    lines: list[OCRLineDetailResponse] = Field(default_factory=list)

class OCRRunSummaryResponse(BaseModel):
    """Summary of an OCR processing run (omits internal filesystem paths)."""
    id: str
    document_id: str
    source_document_sha256: str
    engine: str
    engine_version: str
    os_version: str
    dpi: int
    recognition_level: str
    languages: str
    uses_language_correction: bool
    status: Literal["completed", "partial", "failed"]
    total_pages: int
    pages_with_text: int
    total_lines: int
    duration_ms: float
    peak_rss_bytes: int
    created_at: str
    started_at: str
    completed_at: str
    error_message: str | None = None

class OCRRunDetailResponse(OCRRunSummaryResponse):
    """Complete OCR processing run detail including page list."""
    pages: list[OCRPageSummaryResponse] = Field(default_factory=list)

# ============================================================================
# PracticeGO — Academic Content Regions & Review Schemas (Stage 3.5.5.2 & 3.5.6)
# ============================================================================

class OCRRegionResponse(BaseModel):
    """Classified academic content region with coordinates and signals."""
    id: str
    ocr_run_id: str
    page_number: int
    region_index: int
    primary_type: str
    secondary_types: list[str] = Field(default_factory=list)
    box_x: float
    box_y: float
    box_width: float
    box_height: float
    confidence_signals: dict[str, float] = Field(default_factory=dict)
    raw_text: str
    effective_text: str
    effective_classification: str
    line_count: int
    review_status: str
    specialized_analysis: dict[str, Any] = Field(default_factory=dict)

class OCRCorrectionRequest(BaseModel):
    """Student correction action on an academic region."""
    action: Literal["accept", "edit", "mark_unreadable", "mark_incorrect_classification"]
    corrected_text: str | None = None
    corrected_classification: str | None = None
    notes: str | None = None

class OCRCorrectionResponse(BaseModel):
    """Persisted student correction record."""
    id: str
    region_id: str
    ocr_run_id: str
    page_number: int
    action: str
    original_text: str
    corrected_text: str
    original_classification: str
    corrected_classification: str | None = None
    notes: str | None = None
    created_at: str
    updated_at: str

class OCRReviewProgressResponse(BaseModel):
    """Review completion statistics for a document run."""
    total_regions: int
    pending_count: int
    accepted_count: int
    edited_count: int
    unreadable_count: int
    incorrect_classification_count: int
    is_review_complete: bool

class OCRPageReviewSummaryResponse(BaseModel):
    """Summary of regions and risk flags for a page."""
    page_number: int
    region_count: int
    has_unreviewed: bool
    has_handwriting: bool
    has_code: bool
    has_math: bool
    has_diagram: bool

class OCRDocumentReviewResponse(BaseModel):
    """Document-level review workspace status."""
    document_id: str
    has_ocr_run: bool
    latest_run: OCRRunSummaryResponse | None = None
    review_progress: OCRReviewProgressResponse | None = None
    pages: list[OCRPageReviewSummaryResponse] = Field(default_factory=list)

class OCRPageReviewDetailResponse(BaseModel):
    """Detailed page inspection data with region overlays and specialized analysis."""
    document_id: str
    ocr_run_id: str
    page_number: int
    page_width: float
    page_height: float
    page_status: str
    raw_text: str
    line_count: int
    regions: list[OCRRegionResponse] = Field(default_factory=list)
    page_image_url: str
