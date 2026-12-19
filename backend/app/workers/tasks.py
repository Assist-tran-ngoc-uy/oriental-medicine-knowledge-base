import asyncio
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, select

from app.core.config import get_settings
from app.database.session import SessionLocal
from app.models.entities import (
    Book,
    BookEdition,
    BookFile,
    Chunk,
    ChunkSource,
    DocumentBlock,
    DocumentPage,
    EmbeddingVersion,
    IndexStatus,
    OCRCandidate,
    OCRCandidateDifference,
    OCRCoverageIssue,
    OCRCriticalField,
    OCRLine,
    OCRProcessingAttempt,
    OCRValidationIssue,
    ProcessingJob,
    ProcessingStatus,
    ReviewStatus,
    TerminologyEntry,
    VectorIndexRecord,
)
from app.providers.chunking import strategy_for_book_type
from app.providers.chunking.base import SourceText
from app.services.document_processing import PDFPageExtractor, image_to_page, persist_extracted_page
from app.workers.celery_app import celery_app

settings = get_settings()
PAGE_INDEX_FLAG = "index_ready_pages"


async def next_attempt_offset(session: Any, page_id: UUID) -> int:
    """Attempt numbers stay unique per page across OCR generations; history is never reused."""
    return int(
        await session.scalar(
            select(func.coalesce(func.max(OCRProcessingAttempt.attempt_number), 0)).where(
                OCRProcessingAttempt.page_id == page_id
            )
        )
        or 0
    )


def dispatch_job(job_type: str, job_id: UUID) -> str:
    mapping = {
        "PROCESS": process_document_task,
        "OCR": ocr_document_task,
        "CHUNK": chunk_document_task,
        "EMBED": embed_document_task,
        "REINDEX": embed_document_task,
    }
    task = mapping[job_type].apply_async(args=[str(job_id)])
    return str(task.id)


async def _set_job(
    job_id: UUID,
    status: ProcessingStatus,
    progress: float | None = None,
    error: str | None = None,
) -> ProcessingJob | None:
    async with SessionLocal() as session:
        job = await session.get(ProcessingJob, job_id)
        if job is None:
            return None
        if status == ProcessingStatus.PROCESSING and job.status in {
            ProcessingStatus.PAUSED,
            ProcessingStatus.CANCELLED,
        }:
            return job
        job.status = status
        if progress is not None:
            job.progress = progress
        if error:
            job.safe_error = error[:1000]
        if status == ProcessingStatus.PROCESSING and job.started_at is None:
            job.started_at = datetime.now(UTC)
            job.attempt += 1
        if status in {
            ProcessingStatus.COMPLETED,
            ProcessingStatus.FAILED,
            ProcessingStatus.CANCELLED,
        }:
            job.finished_at = datetime.now(UTC)
        await session.commit()
        return job


def _execute(coro: Any, job_id: str) -> None:
    identifier = UUID(job_id)
    try:
        started = asyncio.run(_set_job(identifier, ProcessingStatus.PROCESSING, 0.0))
        if started is None or started.status in {
            ProcessingStatus.PAUSED,
            ProcessingStatus.CANCELLED,
        }:
            return
        asyncio.run(coro(identifier))
        completed = asyncio.run(_complete_job_if_running(identifier))
        if completed:
            asyncio.run(_enqueue_next_pipeline_job(identifier))
    except Exception as exc:
        asyncio.run(
            _set_job(identifier, ProcessingStatus.FAILED, error=f"{type(exc).__name__}: {exc}")
        )
        asyncio.run(_mark_index_failed(identifier))
        raise


async def _complete_job_if_running(job_id: UUID) -> bool:
    async with SessionLocal() as session:
        job = await session.get(ProcessingJob, job_id)
        if job is None or job.status != ProcessingStatus.PROCESSING:
            return False
        job.status = ProcessingStatus.COMPLETED
        job.progress = 1.0
        job.current_item = job.total_items
        job.finished_at = datetime.now(UTC)
        await session.commit()
        return True


async def _mark_index_failed(job_id: UUID) -> None:
    async with SessionLocal() as session:
        job = await session.get(ProcessingJob, job_id)
        if job is None or job.job_type not in {"EMBED", "REINDEX"}:
            return
        chunks = list(
            (
                await session.scalars(
                    select(Chunk).where(
                        Chunk.book_id == job.book_id,
                        Chunk.index_status == IndexStatus.PROCESSING.value,
                    )
                )
            ).all()
        )
        for chunk in chunks:
            chunk.index_status = IndexStatus.FAILED.value
        await session.commit()


async def _enqueue_next_pipeline_job(job_id: UUID) -> None:
    next_type = {"PROCESS": "OCR", "OCR": "CHUNK", "CHUNK": "EMBED"}
    async with SessionLocal() as session:
        parent = await session.get(ProcessingJob, job_id)
        if parent is None or not parent.parameters.get("auto_pipeline", True):
            return
        job_type = next_type.get(parent.job_type)
        if job_type is None:
            return
        parameters = {
            key: value
            for key, value in parent.parameters.items()
            if key in {"page_start", "page_end", "failed_only", "auto_pipeline"}
        }
        parameters["pipeline_parent_job_id"] = str(parent.id)
        child = ProcessingJob(
            book_id=parent.book_id,
            job_type=job_type,
            status=ProcessingStatus.QUEUED,
            parameters=parameters,
        )
        session.add(child)
        await session.commit()
        await session.refresh(child)
        child.celery_task_id = dispatch_job(job_type, child.id)
        await session.commit()


@celery_app.task(bind=True, autoretry_for=(OSError,), retry_backoff=True, max_retries=3)
def process_document_task(self: Any, job_id: str) -> None:
    _execute(_process_document, job_id)


async def _process_document(job_id: UUID) -> None:
    async with SessionLocal() as session:
        job = await session.get(ProcessingJob, job_id)
        if job is None:
            return
        files = list(
            (
                await session.scalars(
                    select(BookFile)
                    .join(BookEdition)
                    .where(BookEdition.book_id == job.book_id)
                    .order_by(BookFile.created_at)
                )
            ).all()
        )
        if not files:
            raise ValueError("Sách chưa có tệp để xử lý")
        book = await session.get(Book, job.book_id)
        if book:
            book.status = ProcessingStatus.PROCESSING
        page_ranges: list[tuple[BookFile, Path, int, int]] = []
        for file in files:
            source = (settings.storage_root / file.storage_path).resolve()
            if file.mime_type == "application/pdf":
                extractor = PDFPageExtractor(settings.storage_root, settings.ocr_dpi)
                count = extractor.page_count(source)
                if count > settings.max_pdf_pages:
                    raise ValueError(
                        f"PDF có {count} trang, vượt giới hạn {settings.max_pdf_pages}"
                    )
                file.page_count = count
                page_start = max(1, int(job.parameters.get("page_start", 1)))
                page_end = min(count, int(job.parameters.get("page_end", count)))
                page_ranges.append((file, source, page_start, page_end))
            else:
                file.page_count = 1
                page_ranges.append((file, source, 1, 1))
        job.total_items = sum(end - start + 1 for _, _, start, end in page_ranges)
        completed = set(job.checkpoint.get("completed_pages", []))
        job.current_item = len(completed)
        await session.commit()
        for file, source, page_start, page_end in page_ranges:
            if file.mime_type == "application/pdf":
                extractor = PDFPageExtractor(settings.storage_root, settings.ocr_dpi)
                for page_index in range(page_start - 1, page_end):
                    await session.refresh(job)
                    if job.status in {ProcessingStatus.CANCELLED, ProcessingStatus.PAUSED}:
                        return
                    checkpoint_key = f"{file.id}:{page_index + 1}"
                    if checkpoint_key in completed:
                        continue
                    extraction = extractor.extract_page(source, file.id, page_index)
                    await persist_extracted_page(session, file, extraction, settings.ocr_dpi)
                    completed.add(checkpoint_key)
                    job.current_item = len(completed)
                    job.progress = job.current_item / max(1, job.total_items)
                    job.checkpoint = {**job.checkpoint, "completed_pages": sorted(completed)}
                    await session.commit()
            else:
                checkpoint_key = f"{file.id}:1"
                if checkpoint_key in completed:
                    continue
                extraction = image_to_page(source, settings.storage_root, file.id)
                await persist_extracted_page(session, file, extraction, settings.ocr_dpi)
                completed.add(checkpoint_key)
                job.current_item = len(completed)
                job.progress = job.current_item / max(1, job.total_items)
                job.checkpoint = {**job.checkpoint, "completed_pages": sorted(completed)}
                await session.commit()


@celery_app.task(bind=True, autoretry_for=(OSError,), retry_backoff=True, max_retries=2)
def ocr_document_task(self: Any, job_id: str) -> None:
    _execute(_ocr_document, job_id)


async def _ocr_document(job_id: UUID) -> None:
    from app.providers.ocr import PaddleOCRProvider, TesseractOCRProvider
    from app.services.critical_fields import CriticalFieldValidationService
    from app.services.multi_pass_ocr import MultiPassOCRService
    from app.services.ocr_comparison import OCRComparisonService
    from app.services.ocr_validation import validate_ocr_line
    from app.services.text_coverage import TextCoverageValidationService

    provider = PaddleOCRProvider()
    fallback = TesseractOCRProvider() if settings.ocr_enable_tesseract_fallback else None
    multi_pass = MultiPassOCRService(
        provider,
        fallback,
        settings.storage_root / "crops",
        settings.ocr_max_attempts_per_region,
        settings.ocr_medium_confidence,
    )
    comparison_service = OCRComparisonService()
    critical_service = CriticalFieldValidationService()
    coverage_service = TextCoverageValidationService()
    async with SessionLocal() as session:
        job = await session.get(ProcessingJob, job_id)
        if job is None:
            return
        statement = (
            select(DocumentPage)
            .join(BookFile)
            .join(BookEdition)
            .where(BookEdition.book_id == job.book_id)
            .order_by(DocumentPage.page_number)
        )
        if job.parameters.get("failed_only"):
            statement = statement.where(DocumentPage.status == ProcessingStatus.FAILED)
        if start := job.parameters.get("page_start"):
            statement = statement.where(DocumentPage.page_number >= int(start))
        if end := job.parameters.get("page_end"):
            statement = statement.where(DocumentPage.page_number <= int(end))
        pages = list((await session.scalars(statement)).all())
        completed = set(job.checkpoint.get("completed_page_ids", []))
        job.total_items = len(pages)
        job.current_item = len(completed)
        await session.commit()
        term_rows = (
            await session.execute(
                select(TerminologyEntry.canonical_name, TerminologyEntry.term_type)
            )
        ).all()
        terms = [row[0] for row in term_rows]
        term_types = {row[0]: row[1] for row in term_rows}
        for page in pages:
            await session.refresh(job)
            if job.status in {ProcessingStatus.CANCELLED, ProcessingStatus.PAUSED}:
                return
            page_key = str(page.id)
            if page_key in completed:
                continue
            if not page.image_path:
                continue
            text_layer_lines = list(
                (
                    await session.scalars(
                        select(OCRLine).where(
                            OCRLine.page_id == page.id,
                            OCRLine.is_current.is_(True),
                            OCRLine.ocr_model == "PDF_TEXT_LAYER",
                        )
                    )
                ).all()
            )
            if page.text_quality_score and page.text_quality_score >= 0.85 and text_layer_lines:
                completed.add(page_key)
                page.status = ProcessingStatus.REVIEW_REQUIRED
                page.review_status = ReviewStatus.UNREVIEWED
                job.current_item = len(completed)
                job.progress = job.current_item / max(1, job.total_items)
                job.checkpoint = {**job.checkpoint, "completed_page_ids": sorted(completed)}
                await session.commit()
                continue
            generation = (
                int(
                    await session.scalar(
                        select(func.coalesce(func.max(OCRLine.generation), 0)).where(
                            OCRLine.page_id == page.id
                        )
                    )
                    or 0
                )
                + 1
            )
            current_lines = list(
                (
                    await session.scalars(
                        select(OCRLine).where(
                            OCRLine.page_id == page.id, OCRLine.is_current.is_(True)
                        )
                    )
                ).all()
            )
            for old_line in current_lines:
                old_line.is_current = False
                old_line.review_status = ReviewStatus.SUPERSEDED
            image_path = settings.storage_root / page.image_path
            attempts = multi_pass.process(
                image_path, settings.ocr_profile, f"{page.id}-g{generation}"
            )
            persisted_candidates: list[tuple[OCRCandidate, list[list[float]]]] = []
            previous_attempts = await next_attempt_offset(session, page.id)
            for sequence, attempt in enumerate(attempts, start=1):
                first_line = attempt.lines[0] if attempt.lines else None
                attempt_record = OCRProcessingAttempt(
                    page_id=page.id,
                    attempt_number=previous_attempts + sequence,
                    provider=attempt.provider,
                    model_name=first_line.model_name if first_line else "no-result",
                    model_version=first_line.model_version if first_line else "unknown",
                    preprocessing_config={
                        **attempt.preprocessing_config,
                        "pass_number": attempt.attempt_number,
                        "generation": generation,
                    },
                    region_polygon=attempt.region_polygon,
                    raw_text="\n".join(line.text for line in attempt.lines),
                    confidence=(sum(line.confidence for line in attempt.lines) / len(attempt.lines))
                    if attempt.lines
                    else None,
                    processing_time_ms=attempt.processing_time_ms,
                    image_reference=str(
                        Path(attempt.image_reference).relative_to(settings.storage_root)
                    ),
                )
                session.add(attempt_record)
                await session.flush()
                for candidate_index, candidate in enumerate(attempt.lines):
                    candidate_record = OCRCandidate(
                        attempt_id=attempt_record.id,
                        candidate_index=candidate_index,
                        raw_text=candidate.text,
                        confidence=candidate.confidence,
                        polygon=candidate.polygon,
                        language=candidate.language,
                        selected=False,
                    )
                    session.add(candidate_record)
                    await session.flush()
                    persisted_candidates.append((candidate_record, candidate.polygon))
            for left_index, (left, left_polygon) in enumerate(persisted_candidates):
                for right, right_polygon in persisted_candidates[left_index + 1 :]:
                    if (
                        left.attempt_id == right.attempt_id
                        or _polygon_iou(left_polygon, right_polygon) < 0.5
                    ):
                        continue
                    difference = comparison_service.compare(left.raw_text, right.raw_text)
                    session.add(
                        OCRCandidateDifference(
                            left_candidate_id=left.id,
                            right_candidate_id=right.id,
                            character_distance=difference.character_distance,
                            word_distance=difference.word_distance,
                            operations=[item.__dict__ for item in difference.operations],
                            numeric_disagreement=difference.numeric_disagreement,
                            unit_disagreement=difference.unit_disagreement,
                        )
                    )
            lines = multi_pass.select_best_lines(attempts)
            for candidate_record, polygon in persisted_candidates:
                candidate_record.selected = any(
                    candidate_record.raw_text == selected.text
                    and _polygon_iou(polygon, selected.polygon) >= 0.8
                    for selected in lines
                )
            for line_index, result in enumerate(lines):
                block = await session.scalar(
                    select(DocumentBlock).where(
                        DocumentBlock.page_id == page.id,
                        DocumentBlock.reading_order == line_index,
                    )
                )
                if block is None:
                    block = DocumentBlock(
                        page_id=page.id,
                        block_type="TEXT_LINE",
                        reading_order=line_index,
                        polygon=result.polygon,
                        confidence=result.confidence,
                    )
                    session.add(block)
                    await session.flush()
                else:
                    block.polygon = result.polygon
                    block.confidence = result.confidence
                line = OCRLine(
                    page_id=page.id,
                    block_id=block.id,
                    line_index=line_index,
                    raw_text=result.text,
                    normalized_text=result.text.strip(),
                    confidence=result.confidence,
                    polygon=result.polygon,
                    language=result.language,
                    ocr_model=result.model_name,
                    ocr_model_version=result.model_version,
                    reading_order=line_index,
                    generation=generation,
                    is_current=True,
                    review_status=ReviewStatus.VALIDATING,
                )
                session.add(line)
                await session.flush()
                validation_issues = validate_ocr_line(result, settings.ocr_low_confidence, terms)
                session.add_all(
                    [
                        OCRValidationIssue(
                            ocr_line_id=line.id,
                            issue_type=issue.issue_type,
                            severity=issue.severity,
                            message=issue.message,
                            suggestion=issue.suggestion,
                            priority=_issue_priority(issue.issue_type, issue.severity),
                        )
                        for issue in validation_issues
                    ]
                )
                critical_fields = critical_service.extract(result.text, term_types)
                session.add_all(
                    [
                        OCRCriticalField(
                            ocr_line_id=line.id,
                            field_type=field.field_type,
                            raw_value=field.value,
                            start_offset=field.start,
                            end_offset=field.end,
                        )
                        for field in critical_fields
                    ]
                )
                line.review_status = (
                    ReviewStatus.UNCERTAIN
                    if result.confidence < settings.ocr_low_confidence
                    else ReviewStatus.NEEDS_REVIEW
                )
            await session.execute(
                delete(OCRCoverageIssue).where(
                    OCRCoverageIssue.page_id == page.id, OCRCoverageIssue.resolved.is_(False)
                )
            )
            coverage_issues = coverage_service.analyze(image_path, [line.polygon for line in lines])
            session.add_all(
                [
                    OCRCoverageIssue(
                        page_id=page.id,
                        issue_type=issue.issue_type,
                        severity=issue.severity,
                        polygon=issue.polygon,
                        evidence=issue.evidence,
                    )
                    for issue in coverage_issues
                ]
            )
            unresolved_count = len(coverage_issues) + int(
                await session.scalar(
                    select(func.count())
                    .select_from(OCRValidationIssue)
                    .join(OCRLine, OCRLine.id == OCRValidationIssue.ocr_line_id)
                    .where(OCRLine.page_id == page.id, OCRValidationIssue.resolved.is_(False))
                )
                or 0
            )
            page.issue_count = unresolved_count
            page.status = ProcessingStatus.REVIEW_REQUIRED
            page.review_status = (
                ReviewStatus.UNCERTAIN
                if any(
                    line.review_status == ReviewStatus.UNCERTAIN
                    for line in await _page_lines(session, page.id)
                )
                else ReviewStatus.NEEDS_REVIEW
            )
            completed.add(page_key)
            job.current_item = len(completed)
            job.progress = job.current_item / max(1, job.total_items)
            job.checkpoint = {**job.checkpoint, "completed_page_ids": sorted(completed)}
            await session.commit()


@celery_app.task(bind=True)
def chunk_document_task(self: Any, job_id: str) -> None:
    _execute(_chunk_document, job_id)


async def _chunk_document(job_id: UUID) -> None:
    async with SessionLocal() as session:
        job = await session.get(ProcessingJob, job_id)
        if job is None:
            return
        if job.parameters.get("pipeline_parent_job_id"):
            live_index = await session.scalar(
                select(ProcessingJob.id)
                .where(
                    ProcessingJob.book_id == job.book_id,
                    ProcessingJob.job_type == "OCR",
                    ProcessingJob.parameters[PAGE_INDEX_FLAG].as_boolean().is_(True),
                )
                .limit(1)
            )
            if live_index:
                # OCR may have been started by an older worker that still chains this job.
                job.parameters = {**job.parameters, "auto_pipeline": False}
                await session.commit()
                return
        book = await session.get(Book, job.book_id)
        if book is None:
            return
        edition = await session.scalar(
            select(BookEdition)
            .where(BookEdition.book_id == book.id)
            .order_by(BookEdition.created_at)
        )
        if edition is None:
            raise ValueError("Sách chưa có ấn bản")
        rows = (
            await session.execute(
                select(OCRLine, DocumentPage)
                .join(DocumentPage, DocumentPage.id == OCRLine.page_id)
                .join(BookFile, BookFile.id == DocumentPage.file_id)
                .where(
                    BookFile.edition_id == edition.id,
                    OCRLine.is_current.is_(True),
                    OCRLine.review_status.not_in([ReviewStatus.REJECTED, ReviewStatus.SUPERSEDED]),
                )
                .order_by(DocumentPage.page_number, OCRLine.reading_order)
            )
        ).all()
        sources = [
            SourceText(
                text=line.corrected_text or line.normalized_text,
                page_number=page.page_number,
                source_id=str(line.id),
            )
            for line, page in rows
        ]
        if not sources:
            raise ValueError("Chưa có nội dung OCR/text layer có thể sử dụng để chunk")
        drafts = strategy_for_book_type(book.book_type).chunk(sources)
        source_map = {str(line.id): line for line, _ in rows}
        job.total_items = len(drafts)
        await session.commit()
        previous: Chunk | None = None
        for index, draft in enumerate(drafts):
            digest = hashlib.sha256(draft.content.encode("utf-8")).hexdigest()
            chunk = await session.scalar(
                select(Chunk).where(
                    Chunk.edition_id == edition.id,
                    Chunk.content_hash == digest,
                    Chunk.chunking_version == "1.0.0",
                )
            )
            if chunk is None:
                chunk = Chunk(
                    book_id=book.id,
                    edition_id=edition.id,
                    title=draft.title,
                    content=draft.content,
                    content_type=draft.content_type,
                    speaker=draft.speaker,
                    language=book.language,
                    page_start=draft.page_start,
                    page_end=draft.page_end,
                    keywords=[],
                    token_count=max(1, len(draft.content) // 3),
                    content_hash=digest,
                    chunking_version="1.0.0",
                    review_status=ReviewStatus.UNREVIEWED,
                    index_status=IndexStatus.PENDING.value,
                    content_version=1,
                )
                session.add(chunk)
                await session.flush()
            existing_source = await session.scalar(
                select(ChunkSource.id).where(ChunkSource.chunk_id == chunk.id).limit(1)
            )
            if existing_source is None:
                for source_id, start, end in draft.source_spans:
                    line = source_map[source_id]
                    session.add(
                        ChunkSource(
                            chunk_id=chunk.id,
                            ocr_line_id=line.id,
                            start_offset=start,
                            end_offset=end,
                            polygon=line.polygon,
                        )
                    )
            source_lines = [
                source_map[source_id] for source_id in draft.source_ids if source_id in source_map
            ]
            chunk.review_status = _aggregate_review_status(source_lines)
            if chunk.index_status in {IndexStatus.FAILED.value, IndexStatus.STALE.value}:
                chunk.index_status = IndexStatus.PENDING.value
            if previous and previous.next_chunk_id != chunk.id:
                previous.next_chunk_id = chunk.id
                chunk.previous_chunk_id = previous.id
            await session.flush()
            previous = chunk
            job.current_item = index + 1
            job.progress = (index + 1) / max(1, len(drafts))
            await session.commit()


@celery_app.task(bind=True, autoretry_for=(OSError,), retry_backoff=True, max_retries=2)
def embed_document_task(self: Any, job_id: str) -> None:
    _execute(_embed_document, job_id)


async def _embed_document(job_id: UUID) -> None:
    from app.providers.embedding import BGEM3EmbeddingProvider
    from app.providers.vector import QdrantVectorStore
    from app.services.derived_content import chunks_requiring_index
    from app.services.index_quality_gate import VectorIndexingQualityGate

    provider = BGEM3EmbeddingProvider(settings.embedding_model, settings.embedding_batch_size)
    store = QdrantVectorStore(settings.qdrant_url, settings.qdrant_collection)
    store.ensure_collection(provider.dimension)
    quality_gate = VectorIndexingQualityGate()
    config_hash = hashlib.sha256(
        json.dumps(
            {"model": settings.embedding_model, "dimension": provider.dimension}, sort_keys=True
        ).encode()
    ).hexdigest()
    async with SessionLocal() as session:
        job = await session.get(ProcessingJob, job_id)
        if job is None:
            return
        version = await session.scalar(
            select(EmbeddingVersion).where(EmbeddingVersion.config_hash == config_hash)
        )
        if version is None:
            version = EmbeddingVersion(
                model_name=settings.embedding_model,
                model_revision="pinned-by-model-cache",
                dimension=provider.dimension,
                config_hash=config_hash,
                collection_name=settings.qdrant_collection,
            )
            session.add(version)
            await session.flush()
        chunks = await chunks_requiring_index(session, job.book_id)
        job.total_items = len(chunks)
        await session.commit()
        for index in range(0, len(chunks), settings.embedding_batch_size):
            batch = chunks[index : index + settings.embedding_batch_size]
            pending: list[tuple[Chunk, str, str, dict[str, Any]]] = []
            for chunk in batch:
                gate = await quality_gate.evaluate(session, chunk)
                if not gate.allowed:
                    record = await session.scalar(
                        select(VectorIndexRecord).where(
                            VectorIndexRecord.chunk_id == chunk.id,
                            VectorIndexRecord.embedding_version_id == version.id,
                        )
                    )
                    if record:
                        record.status = IndexStatus.FAILED.value
                    chunk.index_status = IndexStatus.FAILED.value
                    continue
                quality = await quality_gate.metadata(session, chunk)
                embedding_text = "\n".join(
                    (
                        f"Sách: {chunk.book_id}",
                        f"Tiêu đề: {chunk.title or ''}",
                        f"Loại: {chunk.content_type}",
                        f"Nội dung:\n{chunk.content}",
                    )
                )
                input_hash = hashlib.sha256(embedding_text.encode("utf-8")).hexdigest()
                payload = _vector_payload(chunk, version, config_hash, quality)
                record = await session.scalar(
                    select(VectorIndexRecord).where(
                        VectorIndexRecord.chunk_id == chunk.id,
                        VectorIndexRecord.embedding_version_id == version.id,
                    )
                )
                if (
                    record is not None
                    and record.indexed_content_hash == chunk.content_hash
                    and chunk.embedding_input_hash == input_hash
                ):
                    store.update_payload(chunk.id, payload)
                    record.status = IndexStatus.INDEXED.value
                    record.indexed_at = datetime.now(UTC)
                    chunk.index_status = IndexStatus.INDEXED.value
                    continue
                chunk.index_status = IndexStatus.PROCESSING.value
                pending.append((chunk, embedding_text, input_hash, payload))
            await session.commit()
            if not pending:
                continue
            texts = [item[1] for item in pending]
            embeddings = provider.encode(texts)
            for (chunk, _, input_hash, payload), embedding in zip(pending, embeddings, strict=True):
                store.upsert(chunk.id, embedding, payload)
                record = await session.scalar(
                    select(VectorIndexRecord).where(
                        VectorIndexRecord.chunk_id == chunk.id,
                        VectorIndexRecord.embedding_version_id == version.id,
                    )
                )
                if record is None:
                    record = VectorIndexRecord(
                        chunk_id=chunk.id,
                        embedding_version_id=version.id,
                        point_id=chunk.id,
                        indexed_content_hash=chunk.content_hash,
                        status=IndexStatus.INDEXED.value,
                    )
                    session.add(record)
                record.indexed_content_hash = chunk.content_hash
                record.status = IndexStatus.INDEXED.value
                record.indexed_at = datetime.now(UTC)
                chunk.index_status = IndexStatus.INDEXED.value
                chunk.embedding_input_hash = input_hash
            job.current_item = min(len(chunks), index + len(batch))
            job.progress = min(1.0, (index + len(batch)) / max(1, len(chunks)))
            await session.commit()


@celery_app.task(bind=True)
def hybrid_query_task(self: Any, payload: dict[str, Any]) -> list[dict[str, Any]]:
    from app.providers.embedding import BGEM3EmbeddingProvider
    from app.providers.vector import QdrantVectorStore

    provider = BGEM3EmbeddingProvider(settings.embedding_model, 1)
    embedding = provider.encode([str(payload["query"])])[0]
    filters = {
        key: payload[key] for key in ("book_id", "language", "content_type") if payload.get(key)
    }
    mode = str(payload.get("mode", "standard"))
    allowed = {
        "quality": [ReviewStatus.VERIFIED.value],
        "standard": [
            ReviewStatus.VERIFIED.value,
            ReviewStatus.UNREVIEWED.value,
            ReviewStatus.NEEDS_REVIEW.value,
            ReviewStatus.NEEDS_SECOND_REVIEW.value,
        ],
        "research": [
            ReviewStatus.VERIFIED.value,
            ReviewStatus.UNREVIEWED.value,
            ReviewStatus.NEEDS_REVIEW.value,
            ReviewStatus.NEEDS_SECOND_REVIEW.value,
            ReviewStatus.UNCERTAIN.value,
        ],
    }[mode]
    filters["review_status"] = allowed
    filters["index_status"] = IndexStatus.INDEXED.value
    if mode == "standard":
        filters["has_critical_issues"] = False
    store = QdrantVectorStore(settings.qdrant_url, settings.qdrant_collection)
    rows = store.hybrid_search(embedding, int(payload.get("limit", 5)), filters)
    return [
        {"chunk_id": str(point_id), "score": score, "payload": point_payload}
        for point_id, score, point_payload in rows
    ]


async def _page_lines(session: Any, page_id: UUID) -> list[OCRLine]:
    return list(
        (
            await session.scalars(
                select(OCRLine).where(OCRLine.page_id == page_id, OCRLine.is_current.is_(True))
            )
        ).all()
    )


def _issue_priority(issue_type: str, severity: str) -> str:
    critical_markers = {
        "NUMERIC_VALUE",
        "DOSAGE",
        "UNIT",
        "DECIMAL",
        "NEGATION",
        "CONTRAINDICATION",
        "CRITICAL_TERM",
    }
    high_markers = {
        "LOW_CONFIDENCE",
        "MISSING_TEXT",
        "CANDIDATE_DISAGREEMENT",
        "UNKNOWN_HAN_CHARACTER",
    }
    if issue_type in critical_markers:
        return "CRITICAL"
    if issue_type in high_markers or severity == "HIGH":
        return "HIGH"
    if severity == "LOW":
        return "LOW"
    return "MEDIUM"


def _aggregate_review_status(lines: list[OCRLine]) -> ReviewStatus:
    statuses = {line.review_status for line in lines}
    if ReviewStatus.UNCERTAIN in statuses or ReviewStatus.NEEDS_RETRY in statuses:
        return ReviewStatus.UNCERTAIN
    if statuses and statuses == {ReviewStatus.VERIFIED}:
        return ReviewStatus.VERIFIED
    if ReviewStatus.NEEDS_REVIEW in statuses or ReviewStatus.NEEDS_SECOND_REVIEW in statuses:
        return ReviewStatus.NEEDS_REVIEW
    return ReviewStatus.UNREVIEWED


def _vector_payload(
    chunk: Chunk, version: EmbeddingVersion, config_hash: str, quality: Any
) -> dict[str, Any]:
    return {
        "book_id": str(chunk.book_id),
        "edition_id": str(chunk.edition_id),
        "chapter_id": str(chunk.chapter_id) if chunk.chapter_id else None,
        "chunk_id": str(chunk.id),
        "parent_id": str(chunk.parent_id) if chunk.parent_id else None,
        "page_start": chunk.page_start,
        "page_end": chunk.page_end,
        "language": chunk.language,
        "content_type": chunk.content_type,
        "ocr_confidence": quality.ocr_confidence,
        "min_ocr_confidence": quality.min_ocr_confidence,
        "review_status": chunk.review_status.value,
        "index_status": IndexStatus.INDEXED.value,
        "has_ocr_issues": quality.has_ocr_issues,
        "has_critical_issues": quality.has_critical_issues,
        "issue_count": quality.issue_count,
        "content_version": chunk.content_version,
        "content_hash": chunk.content_hash,
        "embedding_model": version.model_name,
        "embedding_version": config_hash,
        "indexed_at": datetime.now(UTC).isoformat(),
    }


def _polygon_iou(left: list[list[float]], right: list[list[float]]) -> float:
    def bounds(polygon: list[list[float]]) -> tuple[float, float, float, float]:
        xs, ys = [point[0] for point in polygon], [point[1] for point in polygon]
        return min(xs), min(ys), max(xs), max(ys)

    ax1, ay1, ax2, ay2 = bounds(left)
    bx1, by1, bx2, by2 = bounds(right)
    intersection = max(0.0, min(ax2, bx2) - max(ax1, bx1)) * max(0.0, min(ay2, by2) - max(ay1, by1))
    union = (ax2 - ax1) * (ay2 - ay1) + (bx2 - bx1) * (by2 - by1) - intersection
    return intersection / union if union else 0.0
