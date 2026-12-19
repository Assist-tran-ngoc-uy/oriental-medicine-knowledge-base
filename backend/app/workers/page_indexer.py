"""Index committed OCR pages while recognition of the rest of the book continues."""

import argparse
import asyncio
import hashlib
import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

from kombu.exceptions import OperationalError
from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse
from sqlalchemy import delete, exists, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.database.session import SessionLocal
from app.models.entities import (
    Book,
    BookEdition,
    BookFile,
    Chunk,
    ChunkSource,
    DocumentPage,
    IndexStatus,
    OCRLine,
    ProcessingJob,
    ProcessingStatus,
    ReviewStatus,
)
from app.providers.chunking.base import SourceText
from app.providers.chunking.strategies import GenericSemanticChunker
from app.providers.vector.qdrant import QdrantVectorStore
from app.services.qdrant_content import CONTENT_PAYLOAD_FLAG, publish_missing_content
from app.workers.tasks import PAGE_INDEX_FLAG, _aggregate_review_status, dispatch_job

LOGGER = logging.getLogger(__name__)
PAGE_SCOPE = "live-page:"
SEARCHABLE = OCRLine.review_status.not_in([ReviewStatus.REJECTED, ReviewStatus.SUPERSEDED])
ACTIVE = (ProcessingStatus.QUEUED, ProcessingStatus.PROCESSING, ProcessingStatus.PAUSED)


async def enable_for_ocr_job(job_id: UUID) -> None:
    async with SessionLocal() as session:
        job = await session.get(ProcessingJob, job_id, with_for_update=True)
        if job is None or job.job_type != "OCR":
            raise ValueError("Cần ID của một job OCR")
        job.parameters = {**job.parameters, PAGE_INDEX_FLAG: True, "auto_pipeline": False}
        await session.commit()
        LOGGER.info("Enabled page indexing for book %s", job.book_id)


async def enable_content_for_ocr_job(job_id: UUID) -> None:
    async with SessionLocal() as session:
        job = await session.get(ProcessingJob, job_id, with_for_update=True)
        if job is None or job.job_type != "OCR":
            raise ValueError("Cần ID của một job OCR")
        job.parameters = {**job.parameters, CONTENT_PAYLOAD_FLAG: True}
        await session.commit()
        LOGGER.info("Enabled Qdrant content for book %s", job.book_id)


async def pending_pages(session: AsyncSession, book_id: UUID) -> list[tuple[DocumentPage, UUID]]:
    linked = exists(
        select(ChunkSource.id)
        .join(Chunk, Chunk.id == ChunkSource.chunk_id)
        .where(
            ChunkSource.ocr_line_id == OCRLine.id,
            Chunk.chunking_version.like(f"{PAGE_SCOPE}%"),
            Chunk.index_status != IndexStatus.DELETED.value,
        )
    )
    ready = exists(
        select(OCRLine.id).where(
            OCRLine.page_id == DocumentPage.id,
            OCRLine.is_current.is_(True),
            SEARCHABLE,
            func.length(func.trim(func.coalesce(OCRLine.corrected_text, OCRLine.normalized_text)))
            > 0,
            ~linked,
        )
    )
    rows = await session.execute(
        select(DocumentPage, BookFile.edition_id)
        .join(BookFile, BookFile.id == DocumentPage.file_id)
        .join(BookEdition, BookEdition.id == BookFile.edition_id)
        .where(BookEdition.book_id == book_id, ready)
        .order_by(DocumentPage.page_number, DocumentPage.id)
        .limit(16)
    )
    return [(page, edition_id) for page, edition_id in rows]


async def chunk_ready_page(
    session: AsyncSession, book: Book, page: DocumentPage, edition_id: UUID
) -> None:
    lines = list(
        await session.scalars(
            select(OCRLine)
            .where(OCRLine.page_id == page.id, OCRLine.is_current.is_(True), SEARCHABLE)
            .order_by(OCRLine.reading_order, OCRLine.id)
            .with_for_update()
        )
    )
    source_map = {str(line.id): line for line in lines}
    drafts = GenericSemanticChunker().chunk(
        [
            SourceText(line.corrected_text or line.normalized_text, page.page_number, str(line.id))
            for line in lines
        ]
    )
    # UUID hex leaves room for the slot while respecting the schema's 50 character limit.
    prefix = f"{PAGE_SCOPE}{page.id.hex}:"
    existing = {
        chunk.chunking_version: chunk
        for chunk in await session.scalars(
            select(Chunk)
            .where(Chunk.edition_id == edition_id, Chunk.chunking_version.like(f"{prefix}%"))
            .with_for_update()
        )
    }
    for slot, draft in enumerate(drafts):
        key = f"{prefix}{slot}"
        digest = hashlib.sha256(draft.content.encode("utf-8")).hexdigest()
        chunk = existing.pop(key, None)
        if chunk is None:
            chunk = Chunk(
                book_id=book.id,
                edition_id=edition_id,
                chunking_version=key,
                content_type=draft.content_type,
                language=book.language,
                page_start=page.page_number,
                page_end=page.page_number,
                content_version=1,
            )
            session.add(chunk)
        else:
            # Stable point ID after a page is OCRed again; invalidate the previous payload.
            chunk.content_version += 1
            await session.execute(delete(ChunkSource).where(ChunkSource.chunk_id == chunk.id))
        chunk.content = draft.content
        chunk.content_hash = digest
        chunk.token_count = max(1, len(draft.content) // 3)
        chunk.review_status = _aggregate_review_status(
            [source_map[key] for key in draft.source_ids]
        )
        chunk.index_status = IndexStatus.PENDING.value
        chunk.embedding_input_hash = None
        await session.flush()
        session.add_all(
            [
                ChunkSource(
                    chunk_id=chunk.id,
                    ocr_line_id=source_map[source_id].id,
                    start_offset=start,
                    end_offset=end,
                    polygon=source_map[source_id].polygon,
                )
                for source_id, start, end in draft.source_spans
            ]
        )
    for obsolete in existing.values():
        obsolete.review_status = ReviewStatus.SUPERSEDED
        obsolete.index_status = IndexStatus.DELETED.value


async def enqueue_embeddings(session: AsyncSession, book_id: UUID) -> None:
    jobs = select(ProcessingJob).where(
        ProcessingJob.book_id == book_id, ProcessingJob.job_type.in_(["EMBED", "REINDEX"])
    )
    active = await session.scalar(
        jobs.where(ProcessingJob.status.in_(ACTIVE)).order_by(ProcessingJob.created_at).limit(1)
    )
    if active and not (
        active.status == ProcessingStatus.QUEUED
        and active.celery_task_id is None
        and active.parameters.get(PAGE_INDEX_FLAG)
    ):
        return
    if active is None:
        pending = await session.scalar(
            select(Chunk.id)
            .where(
                Chunk.book_id == book_id,
                Chunk.chunking_version.like(f"{PAGE_SCOPE}%"),
                Chunk.index_status.in_([IndexStatus.PENDING.value, IndexStatus.STALE.value]),
            )
            .limit(1)
        )
        if pending is None:
            return
        recent_failure = await session.scalar(
            jobs.where(
                ProcessingJob.status == ProcessingStatus.FAILED,
                ProcessingJob.finished_at > datetime.now(UTC) - timedelta(minutes=1),
            ).limit(1)
        )
        if recent_failure:
            return
        active = ProcessingJob(
            book_id=book_id,
            job_type="EMBED",
            status=ProcessingStatus.QUEUED,
            parameters={PAGE_INDEX_FLAG: True},
        )
        session.add(active)
        await session.commit()
    active.celery_task_id = dispatch_job("EMBED", active.id)
    await session.commit()


async def tick() -> None:
    async with SessionLocal() as session:
        book_ids = list(
            await session.scalars(
                select(ProcessingJob.book_id)
                .where(
                    ProcessingJob.job_type == "OCR",
                    ProcessingJob.parameters[PAGE_INDEX_FLAG].as_boolean().is_(True),
                )
                .distinct()
            )
        )
    for book_id in book_ids:
        async with SessionLocal() as session:
            book = await session.get(Book, book_id, with_for_update=True)
            if book is None:
                continue
            pages = await pending_pages(session, book_id)
            for page, edition_id in pages:
                await chunk_ready_page(session, book, page, edition_id)
            await session.commit()
            if pages:
                LOGGER.info(
                    "Chunked pages %s for book %s", [page.page_number for page, _ in pages], book_id
                )
            await enqueue_embeddings(session, book_id)


async def watch() -> None:
    store: QdrantVectorStore | None = None
    while True:
        try:
            await tick()
        except (SQLAlchemyError, OperationalError):
            LOGGER.exception("Page indexing will retry")
        try:
            async with SessionLocal() as session:
                book_ids = list(
                    await session.scalars(
                        select(ProcessingJob.book_id)
                        .where(
                            ProcessingJob.job_type == "OCR",
                            ProcessingJob.parameters[CONTENT_PAYLOAD_FLAG].as_boolean().is_(True),
                        )
                        .distinct()
                    )
                )
                if book_ids and store is None:
                    settings = get_settings()
                    store = QdrantVectorStore(settings.qdrant_url, settings.qdrant_collection)
                if store is not None:
                    for book_id in book_ids:
                        count = await publish_missing_content(session, store, book_id)
                        if count:
                            LOGGER.info(
                                "Submitted %s text payload updates for book %s", count, book_id
                            )
        except (SQLAlchemyError, ResponseHandlingException, UnexpectedResponse):
            LOGGER.exception("Qdrant text payload sync will retry")
        await asyncio.sleep(8)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--enable", type=UUID, metavar="OCR_JOB_ID")
    group.add_argument("--publish-content", type=UUID, metavar="OCR_JOB_ID")
    args = parser.parse_args()
    if args.enable:
        asyncio.run(enable_for_ocr_job(args.enable))
    elif args.publish_content:
        asyncio.run(enable_content_for_ocr_job(args.publish_content))
    else:
        asyncio.run(watch())


if __name__ == "__main__":
    main()
