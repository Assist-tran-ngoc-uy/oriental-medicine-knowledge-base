from __future__ import annotations

import enum
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class BookType(str, enum.Enum):
    CLASSICAL_MEDICINE = "CLASSICAL_MEDICINE"
    DICTIONARY = "DICTIONARY"
    HERBAL_MEDICINE = "HERBAL_MEDICINE"
    PRESCRIPTION = "PRESCRIPTION"
    ACUPUNCTURE = "ACUPUNCTURE"
    MEDICAL_CASE = "MEDICAL_CASE"
    TEXTBOOK = "TEXTBOOK"
    GENERAL = "GENERAL"


class ProcessingStatus(str, enum.Enum):
    UPLOADED = "UPLOADED"
    QUEUED = "QUEUED"
    PROCESSING = "PROCESSING"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    PAUSED = "PAUSED"


class ReviewStatus(str, enum.Enum):
    UNREVIEWED = "UNREVIEWED"
    RAW = "RAW"
    VALIDATING = "VALIDATING"
    NEEDS_RETRY = "NEEDS_RETRY"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    NEEDS_SECOND_REVIEW = "NEEDS_SECOND_REVIEW"
    UNCERTAIN = "UNCERTAIN"
    VERIFIED = "VERIFIED"
    REJECTED = "REJECTED"
    SUPERSEDED = "SUPERSEDED"


class IndexStatus(str, enum.Enum):
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    INDEXED = "INDEXED"
    STALE = "STALE"
    FAILED = "FAILED"
    DELETED = "DELETED"


class Role(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "roles"
    name: Mapped[str] = mapped_column(String(50), unique=True)
    permissions: Mapped[list[str]] = mapped_column(JSON, default=list)


class User(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "users"
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(512))
    role_id: Mapped[UUID] = mapped_column(ForeignKey("roles.id"), index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    token_version: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class Book(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "books"
    title: Mapped[str] = mapped_column(String(500), index=True)
    han_title: Mapped[str | None] = mapped_column(String(500))
    alternate_titles: Mapped[list[str]] = mapped_column(JSON, default=list)
    author: Mapped[str | None] = mapped_column(String(500), index=True)
    translator: Mapped[str | None] = mapped_column(String(500))
    description: Mapped[str | None] = mapped_column(Text)
    book_type: Mapped[BookType] = mapped_column(Enum(BookType), default=BookType.GENERAL)
    language: Mapped[str] = mapped_column(String(50), default="vi")
    status: Mapped[ProcessingStatus] = mapped_column(
        Enum(ProcessingStatus), default=ProcessingStatus.UPLOADED, index=True
    )
    cover_path: Mapped[str | None] = mapped_column(String(1000))


class BookEdition(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "book_editions"
    book_id: Mapped[UUID] = mapped_column(ForeignKey("books.id", ondelete="CASCADE"), index=True)
    publisher: Mapped[str | None] = mapped_column(String(500))
    publication_year: Mapped[int | None] = mapped_column(Integer)
    version_label: Mapped[str | None] = mapped_column(String(200))
    isbn: Mapped[str | None] = mapped_column(String(32))
    __table_args__ = (
        UniqueConstraint("book_id", "publisher", "publication_year", "version_label"),
    )


class BookFile(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "book_files"
    edition_id: Mapped[UUID] = mapped_column(
        ForeignKey("book_editions.id", ondelete="CASCADE"), index=True
    )
    original_name: Mapped[str] = mapped_column(String(500))
    storage_path: Mapped[str] = mapped_column(String(1000))
    mime_type: Mapped[str] = mapped_column(String(100))
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    page_count: Mapped[int | None] = mapped_column(Integer)
    __table_args__ = (UniqueConstraint("edition_id", "sha256"),)


class DocumentPage(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "document_pages"
    file_id: Mapped[UUID] = mapped_column(ForeignKey("book_files.id", ondelete="CASCADE"))
    page_number: Mapped[int] = mapped_column(Integer)
    image_path: Mapped[str | None] = mapped_column(String(1000))
    original_width: Mapped[int | None] = mapped_column(Integer)
    original_height: Mapped[int | None] = mapped_column(Integer)
    dpi: Mapped[int | None] = mapped_column(Integer)
    transform: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    extracted_text: Mapped[str | None] = mapped_column(Text)
    text_quality_score: Mapped[float | None] = mapped_column(Float)
    status: Mapped[ProcessingStatus] = mapped_column(
        Enum(ProcessingStatus), default=ProcessingStatus.QUEUED, index=True
    )
    review_status: Mapped[ReviewStatus] = mapped_column(
        Enum(ReviewStatus), default=ReviewStatus.RAW, index=True
    )
    version: Mapped[int] = mapped_column(Integer, default=1)
    issue_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    __table_args__ = (UniqueConstraint("file_id", "page_number"),)


class DocumentBlock(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "document_blocks"
    page_id: Mapped[UUID] = mapped_column(ForeignKey("document_pages.id", ondelete="CASCADE"))
    block_type: Mapped[str] = mapped_column(String(50), default="UNKNOWN")
    reading_order: Mapped[int] = mapped_column(Integer)
    polygon: Mapped[list[list[float]]] = mapped_column(JSON)
    confidence: Mapped[float | None] = mapped_column(Float)
    include_in_embedding: Mapped[bool] = mapped_column(Boolean, default=True)
    __table_args__ = (UniqueConstraint("page_id", "reading_order"),)


class OCRLine(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "ocr_lines"
    page_id: Mapped[UUID] = mapped_column(ForeignKey("document_pages.id", ondelete="CASCADE"))
    block_id: Mapped[UUID | None] = mapped_column(ForeignKey("document_blocks.id"))
    line_index: Mapped[int] = mapped_column(Integer)
    raw_text: Mapped[str] = mapped_column(Text)
    normalized_text: Mapped[str] = mapped_column(Text)
    corrected_text: Mapped[str | None] = mapped_column(Text)
    confidence: Mapped[float] = mapped_column(Float)
    polygon: Mapped[list[list[float]]] = mapped_column(JSON)
    language: Mapped[str] = mapped_column(String(20))
    ocr_model: Mapped[str] = mapped_column(String(200))
    ocr_model_version: Mapped[str] = mapped_column(String(100))
    review_status: Mapped[ReviewStatus] = mapped_column(
        Enum(ReviewStatus), default=ReviewStatus.RAW, index=True
    )
    reading_order: Mapped[int] = mapped_column(Integer)
    version: Mapped[int] = mapped_column(Integer, default=1)
    generation: Mapped[int] = mapped_column(Integer, default=1)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    __table_args__ = (UniqueConstraint("page_id", "generation", "line_index"),)


class OCRRevision(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "ocr_revisions"
    ocr_line_id: Mapped[UUID] = mapped_column(ForeignKey("ocr_lines.id", ondelete="CASCADE"))
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    previous_text: Mapped[str | None] = mapped_column(Text)
    new_text: Mapped[str] = mapped_column(Text)
    reason: Mapped[str | None] = mapped_column(String(500))
    source_version: Mapped[int] = mapped_column(Integer)


class OCRValidationIssue(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "ocr_validation_issues"
    ocr_line_id: Mapped[UUID] = mapped_column(ForeignKey("ocr_lines.id", ondelete="CASCADE"))
    issue_type: Mapped[str] = mapped_column(String(100), index=True)
    severity: Mapped[str] = mapped_column(String(20))
    message: Mapped[str] = mapped_column(String(1000))
    suggestion: Mapped[str | None] = mapped_column(Text)
    priority: Mapped[str] = mapped_column(String(20), default="MEDIUM", index=True)
    resolved: Mapped[bool] = mapped_column(Boolean, default=False, index=True)


class OCRProcessingAttempt(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "ocr_processing_attempts"
    page_id: Mapped[UUID] = mapped_column(
        ForeignKey("document_pages.id", ondelete="CASCADE"), index=True
    )
    attempt_number: Mapped[int] = mapped_column(Integer)
    provider: Mapped[str] = mapped_column(String(100), index=True)
    model_name: Mapped[str] = mapped_column(String(300))
    model_version: Mapped[str] = mapped_column(String(100))
    preprocessing_config: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    region_polygon: Mapped[list[list[float]] | None] = mapped_column(JSON)
    raw_text: Mapped[str] = mapped_column(Text, default="")
    confidence: Mapped[float | None] = mapped_column(Float)
    processing_time_ms: Mapped[int] = mapped_column(Integer)
    image_reference: Mapped[str] = mapped_column(String(1000))
    status: Mapped[str] = mapped_column(String(30), default="COMPLETED")
    __table_args__ = (UniqueConstraint("page_id", "attempt_number", "image_reference"),)


class OCRCandidate(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "ocr_candidates"
    attempt_id: Mapped[UUID] = mapped_column(
        ForeignKey("ocr_processing_attempts.id", ondelete="CASCADE"), index=True
    )
    candidate_index: Mapped[int] = mapped_column(Integer)
    raw_text: Mapped[str] = mapped_column(Text)
    confidence: Mapped[float | None] = mapped_column(Float)
    polygon: Mapped[list[list[float]]] = mapped_column(JSON)
    language: Mapped[str] = mapped_column(String(20))
    selected: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    __table_args__ = (UniqueConstraint("attempt_id", "candidate_index"),)


class OCRCandidateDifference(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "ocr_candidate_differences"
    left_candidate_id: Mapped[UUID] = mapped_column(
        ForeignKey("ocr_candidates.id", ondelete="CASCADE")
    )
    right_candidate_id: Mapped[UUID] = mapped_column(
        ForeignKey("ocr_candidates.id", ondelete="CASCADE")
    )
    character_distance: Mapped[int] = mapped_column(Integer)
    word_distance: Mapped[int] = mapped_column(Integer)
    operations: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    numeric_disagreement: Mapped[bool] = mapped_column(Boolean, default=False)
    unit_disagreement: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = (UniqueConstraint("left_candidate_id", "right_candidate_id"),)


class OCRCoverageIssue(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "ocr_coverage_issues"
    page_id: Mapped[UUID] = mapped_column(
        ForeignKey("document_pages.id", ondelete="CASCADE"), index=True
    )
    issue_type: Mapped[str] = mapped_column(String(100), index=True)
    severity: Mapped[str] = mapped_column(String(20))
    polygon: Mapped[list[list[float]]] = mapped_column(JSON)
    evidence: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    resolved: Mapped[bool] = mapped_column(Boolean, default=False, index=True)


class OCRCriticalField(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "ocr_critical_fields"
    ocr_line_id: Mapped[UUID] = mapped_column(
        ForeignKey("ocr_lines.id", ondelete="CASCADE"), index=True
    )
    field_type: Mapped[str] = mapped_column(String(50), index=True)
    raw_value: Mapped[str] = mapped_column(Text)
    start_offset: Mapped[int] = mapped_column(Integer)
    end_offset: Mapped[int] = mapped_column(Integer)
    verified: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    verified_value: Mapped[str | None] = mapped_column(Text)
    verified_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    version: Mapped[int] = mapped_column(Integer, default=1)


class OCRReviewAssignment(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "ocr_review_assignments"
    ocr_line_id: Mapped[UUID] = mapped_column(
        ForeignKey("ocr_lines.id", ondelete="CASCADE"), index=True
    )
    reviewer_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    review_level: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(30), default="ASSIGNED", index=True)
    assigned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (UniqueConstraint("ocr_line_id", "reviewer_id", "review_level"),)


class OCRVerification(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "ocr_verifications"
    ocr_line_id: Mapped[UUID] = mapped_column(
        ForeignKey("ocr_lines.id", ondelete="CASCADE"), index=True
    )
    reviewer_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    decision: Mapped[str] = mapped_column(String(30))
    source_version: Mapped[int] = mapped_column(Integer)
    note: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (UniqueConstraint("ocr_line_id", "reviewer_id", "source_version"),)


class DocumentNode(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "document_nodes"
    edition_id: Mapped[UUID] = mapped_column(ForeignKey("book_editions.id", ondelete="CASCADE"))
    parent_id: Mapped[UUID | None] = mapped_column(ForeignKey("document_nodes.id"))
    node_type: Mapped[str] = mapped_column(String(50))
    content_type: Mapped[str] = mapped_column(String(50), default="ORIGINAL_TEXT")
    title: Mapped[str | None] = mapped_column(String(1000))
    order_index: Mapped[int] = mapped_column(Integer)
    review_status: Mapped[ReviewStatus] = mapped_column(Enum(ReviewStatus))


class TerminologyEntry(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "terminology_entries"
    canonical_name: Mapped[str] = mapped_column(String(500), index=True)
    hanzi: Mapped[str | None] = mapped_column(String(500), index=True)
    pronunciation: Mapped[str | None] = mapped_column(String(500))
    term_type: Mapped[str] = mapped_column(String(50), index=True)
    description: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str | None] = mapped_column(String(1000))
    verified: Mapped[bool] = mapped_column(Boolean, default=False, index=True)


class TerminologyAlias(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "terminology_aliases"
    entry_id: Mapped[UUID] = mapped_column(
        ForeignKey("terminology_entries.id", ondelete="CASCADE"), index=True
    )
    alias: Mapped[str] = mapped_column(String(500), index=True)
    __table_args__ = (UniqueConstraint("entry_id", "alias"),)


class Chunk(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "chunks"
    book_id: Mapped[UUID] = mapped_column(ForeignKey("books.id", ondelete="CASCADE"), index=True)
    edition_id: Mapped[UUID] = mapped_column(ForeignKey("book_editions.id"), index=True)
    chapter_id: Mapped[UUID | None] = mapped_column(ForeignKey("document_nodes.id"))
    parent_id: Mapped[UUID | None] = mapped_column(ForeignKey("chunks.id"))
    previous_chunk_id: Mapped[UUID | None] = mapped_column(ForeignKey("chunks.id"))
    next_chunk_id: Mapped[UUID | None] = mapped_column(ForeignKey("chunks.id"))
    title: Mapped[str | None] = mapped_column(String(1000))
    content: Mapped[str] = mapped_column(Text)
    content_type: Mapped[str] = mapped_column(String(50))
    speaker: Mapped[str | None] = mapped_column(String(200))
    language: Mapped[str] = mapped_column(String(20))
    page_start: Mapped[int] = mapped_column(Integer)
    page_end: Mapped[int] = mapped_column(Integer)
    keywords: Mapped[list[str]] = mapped_column(JSON, default=list)
    token_count: Mapped[int] = mapped_column(Integer)
    content_hash: Mapped[str] = mapped_column(String(64), index=True)
    chunking_version: Mapped[str] = mapped_column(String(50))
    review_status: Mapped[ReviewStatus] = mapped_column(Enum(ReviewStatus), index=True)
    index_status: Mapped[str] = mapped_column(
        String(30), default=IndexStatus.PENDING.value, index=True
    )
    content_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    embedding_input_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    __table_args__ = (UniqueConstraint("edition_id", "content_hash", "chunking_version"),)


class ChunkSource(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "chunk_sources"
    chunk_id: Mapped[UUID] = mapped_column(ForeignKey("chunks.id", ondelete="CASCADE"))
    ocr_line_id: Mapped[UUID] = mapped_column(ForeignKey("ocr_lines.id"))
    start_offset: Mapped[int] = mapped_column(Integer)
    end_offset: Mapped[int] = mapped_column(Integer)
    polygon: Mapped[list[list[float]]] = mapped_column(JSON)
    __table_args__ = (UniqueConstraint("chunk_id", "ocr_line_id", "start_offset", "end_offset"),)


class ChunkRelation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "chunk_relations"
    source_chunk_id: Mapped[UUID] = mapped_column(ForeignKey("chunks.id", ondelete="CASCADE"))
    target_chunk_id: Mapped[UUID] = mapped_column(ForeignKey("chunks.id", ondelete="CASCADE"))
    relation_type: Mapped[str] = mapped_column(String(50))
    __table_args__ = (UniqueConstraint("source_chunk_id", "target_chunk_id", "relation_type"),)


class EmbeddingVersion(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "embedding_versions"
    model_name: Mapped[str] = mapped_column(String(500))
    model_revision: Mapped[str] = mapped_column(String(200))
    dimension: Mapped[int] = mapped_column(Integer)
    config_hash: Mapped[str] = mapped_column(String(64), unique=True)
    collection_name: Mapped[str] = mapped_column(String(200), unique=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class VectorIndexRecord(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "vector_index_records"
    chunk_id: Mapped[UUID] = mapped_column(ForeignKey("chunks.id", ondelete="CASCADE"))
    embedding_version_id: Mapped[UUID] = mapped_column(ForeignKey("embedding_versions.id"))
    point_id: Mapped[UUID] = mapped_column(Uuid, unique=True)
    indexed_content_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(30), index=True)
    indexed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (UniqueConstraint("chunk_id", "embedding_version_id"),)


class ProcessingJob(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "processing_jobs"
    book_id: Mapped[UUID] = mapped_column(ForeignKey("books.id", ondelete="CASCADE"), index=True)
    job_type: Mapped[str] = mapped_column(String(50), index=True)
    status: Mapped[ProcessingStatus] = mapped_column(Enum(ProcessingStatus), index=True)
    progress: Mapped[float] = mapped_column(Float, default=0)
    parameters: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    safe_error: Mapped[str | None] = mapped_column(String(1000))
    attempt: Mapped[int] = mapped_column(Integer, default=0)
    celery_task_id: Mapped[str | None] = mapped_column(String(100))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    current_item: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_items: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    checkpoint: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class ProcessingJobStep(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "processing_job_steps"
    job_id: Mapped[UUID] = mapped_column(ForeignKey("processing_jobs.id", ondelete="CASCADE"))
    step_name: Mapped[str] = mapped_column(String(50))
    status: Mapped[ProcessingStatus] = mapped_column(Enum(ProcessingStatus))
    progress: Mapped[float] = mapped_column(Float, default=0)
    checkpoint: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    safe_error: Mapped[str | None] = mapped_column(String(1000))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (UniqueConstraint("job_id", "step_name"),)


class OutboxEvent(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "outbox_events"
    aggregate_type: Mapped[str] = mapped_column(String(50))
    aggregate_id: Mapped[UUID] = mapped_column(Uuid, index=True)
    event_type: Mapped[str] = mapped_column(String(100), index=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)


class AuditLog(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "audit_logs"
    user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"), index=True)
    action: Mapped[str] = mapped_column(String(100), index=True)
    entity_type: Mapped[str] = mapped_column(String(100))
    entity_id: Mapped[UUID | None] = mapped_column(Uuid)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    ip_hash: Mapped[bytes | None] = mapped_column(LargeBinary(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class GroundTruthDataset(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "ground_truth_datasets"
    name: Mapped[str] = mapped_column(String(300), unique=True)
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(30), default="DRAFT", index=True)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    calibration_count: Mapped[int] = mapped_column(Integer, default=0)
    evaluation_count: Mapped[int] = mapped_column(Integer, default=0)


class GroundTruthSample(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "ground_truth_samples"
    dataset_id: Mapped[UUID] = mapped_column(
        ForeignKey("ground_truth_datasets.id", ondelete="CASCADE"), index=True
    )
    page_id: Mapped[UUID] = mapped_column(ForeignKey("document_pages.id"), index=True)
    split: Mapped[str] = mapped_column(String(20), index=True)
    ground_truth_text: Mapped[str] = mapped_column(Text)
    version: Mapped[int] = mapped_column(Integer, default=1)
    verified_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    independently_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = (UniqueConstraint("dataset_id", "page_id", "version"),)


class BenchmarkRun(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "benchmark_runs"
    dataset_id: Mapped[UUID] = mapped_column(ForeignKey("ground_truth_datasets.id"), index=True)
    model_name: Mapped[str] = mapped_column(String(300))
    model_version: Mapped[str] = mapped_column(String(100))
    preprocessing_config: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(30), index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class BenchmarkMetric(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "benchmark_metrics"
    run_id: Mapped[UUID] = mapped_column(
        ForeignKey("benchmark_runs.id", ondelete="CASCADE"), index=True
    )
    sample_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("ground_truth_samples.id"), index=True
    )
    metric_name: Mapped[str] = mapped_column(String(100), index=True)
    metric_value: Mapped[float | None] = mapped_column(Float)
    aggregation: Mapped[str] = mapped_column(String(30), default="SAMPLE")
    dimensions: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


Index("ix_ocr_attempt_page_provider", OCRProcessingAttempt.page_id, OCRProcessingAttempt.provider)
Index("ix_coverage_page_open", OCRCoverageIssue.page_id, OCRCoverageIssue.resolved)
Index("ix_critical_line_open", OCRCriticalField.ocr_line_id, OCRCriticalField.verified)


Index("ix_pages_file_status", DocumentPage.file_id, DocumentPage.status)
Index("ix_ocr_lines_page_order", OCRLine.page_id, OCRLine.reading_order)
Index("ix_chunks_book_review", Chunk.book_id, Chunk.review_status)
Index("ix_outbox_unprocessed", OutboxEvent.processed_at, OutboxEvent.event_type)
