from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.entities import BookType, ProcessingStatus, ReviewStatus


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    expires_in: int
    token_type: Literal["bearer"] = "bearer"  # noqa: S105


class LoginRequest(BaseModel):
    email: str
    password: str


class RefreshRequest(BaseModel):
    refresh_token: str


class UserResponse(ORMModel):
    id: UUID
    email: str
    is_active: bool
    role: str
    permissions: list[str]


class UserCreate(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=12, max_length=256)
    role: Literal["admin", "editor", "reviewer", "viewer"]


class UserUpdate(BaseModel):
    role: Literal["admin", "editor", "reviewer", "viewer"] | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=12, max_length=256)


class BookCreate(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    han_title: str | None = Field(default=None, max_length=500)
    alternate_titles: list[str] = Field(default_factory=list)
    author: str | None = Field(default=None, max_length=500)
    translator: str | None = Field(default=None, max_length=500)
    description: str | None = None
    book_type: BookType = BookType.GENERAL
    language: str = Field(default="vi", max_length=50)
    publisher: str | None = None
    publication_year: int | None = Field(default=None, ge=1, le=3000)
    version_label: str | None = None


class BookUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=500)
    han_title: str | None = None
    alternate_titles: list[str] | None = None
    author: str | None = None
    translator: str | None = None
    description: str | None = None
    book_type: BookType | None = None
    language: str | None = None


class BookResponse(ORMModel):
    id: UUID
    title: str
    han_title: str | None
    alternate_titles: list[str]
    author: str | None
    translator: str | None
    description: str | None
    book_type: BookType
    language: str
    status: ProcessingStatus
    created_at: datetime
    updated_at: datetime


class PaginatedBooks(BaseModel):
    items: list[BookResponse]
    total: int
    page: int
    page_size: int


class UploadResponse(BaseModel):
    file_id: UUID
    sha256: str
    size_bytes: int
    mime_type: str
    duplicate: bool = False


class PageResponse(ORMModel):
    id: UUID
    file_id: UUID
    page_number: int
    image_path: str | None
    original_width: int | None
    original_height: int | None
    dpi: int | None
    status: ProcessingStatus
    review_status: ReviewStatus
    version: int
    issue_count: int
    text_quality_score: float | None


class OCRLineResponse(ORMModel):
    id: UUID
    page_id: UUID
    block_id: UUID | None
    line_index: int
    raw_text: str
    normalized_text: str
    corrected_text: str | None
    confidence: float
    polygon: list[list[float]]
    language: str
    ocr_model: str
    ocr_model_version: str
    review_status: ReviewStatus
    reading_order: int
    version: int


class OCRLineUpdate(BaseModel):
    corrected_text: str = Field(max_length=20_000)
    version: int = Field(ge=1)
    review_status: ReviewStatus | None = None
    reason: str | None = Field(default=None, max_length=500)
    verify_critical_fields: bool = False


class RevisionResponse(ORMModel):
    id: UUID
    previous_text: str | None
    new_text: str
    reason: str | None
    source_version: int
    created_at: datetime


class JobResponse(ORMModel):
    id: UUID
    book_id: UUID
    job_type: str
    status: ProcessingStatus
    progress: float
    parameters: dict[str, Any]
    safe_error: str | None
    attempt: int
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime
    current_item: int
    total_items: int
    checkpoint: dict[str, Any]


class ProcessRequest(BaseModel):
    page_start: int | None = Field(default=None, ge=1)
    page_end: int | None = Field(default=None, ge=1)
    failed_only: bool = False
    auto_pipeline: bool = True


class TerminologyCreate(BaseModel):
    canonical_name: str = Field(min_length=1, max_length=500)
    hanzi: str | None = None
    pronunciation: str | None = None
    aliases: list[str] = Field(default_factory=list)
    term_type: str
    description: str | None = None
    source: str | None = None
    verified: bool = False


class TerminologyResponse(ORMModel):
    id: UUID
    canonical_name: str
    hanzi: str | None
    pronunciation: str | None
    term_type: str
    description: str | None
    source: str | None
    verified: bool


class ChunkResponse(ORMModel):
    id: UUID
    book_id: UUID
    edition_id: UUID
    chapter_id: UUID | None
    parent_id: UUID | None
    title: str | None
    content: str
    content_type: str
    speaker: str | None
    language: str
    page_start: int
    page_end: int
    keywords: list[str]
    token_count: int
    review_status: ReviewStatus
    index_status: str
    content_version: int


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    book_id: UUID | None = None
    language: str | None = None
    content_type: str | None = None
    limit: int = Field(default=5, ge=1, le=50)
    mode: Literal["quality", "standard", "research"] = "standard"


class SearchHit(BaseModel):
    chunk_id: UUID
    content: str
    title: str | None
    book_id: UUID
    page_start: int
    page_end: int
    content_type: str
    score: float
    retrieval_method: str
    review_status: ReviewStatus
    warning: str | None = None


class GroundTruthDatasetCreate(BaseModel):
    name: str = Field(min_length=1, max_length=300)
    description: str | None = None


class GroundTruthSampleCreate(BaseModel):
    page_id: UUID
    split: Literal["CALIBRATION", "EVALUATION"]
    ground_truth_text: str = Field(min_length=1)
    independently_verified: bool = False


class TerminologyImportError(BaseModel):
    row: int
    message: str


class TerminologyImportResult(BaseModel):
    dry_run: bool
    created: int
    updated: int
    unchanged: int
    errors: list[TerminologyImportError]


class BenchmarkRunCreate(BaseModel):
    split: Literal["EVALUATION", "CALIBRATION"] = "EVALUATION"
    note: str | None = Field(default=None, max_length=500)


class BenchmarkMetricResponse(BaseModel):
    metric_name: str
    metric_value: float | None
    aggregation: str
    sample_id: UUID | None
    dimensions: dict[str, Any]


class BenchmarkRunResponse(BaseModel):
    id: UUID
    dataset_id: UUID
    model_name: str
    model_version: str
    status: str
    preprocessing_config: dict[str, Any]
    started_at: datetime
    finished_at: datetime | None
    summary: list[BenchmarkMetricResponse]
    samples: list[BenchmarkMetricResponse] = Field(default_factory=list)
