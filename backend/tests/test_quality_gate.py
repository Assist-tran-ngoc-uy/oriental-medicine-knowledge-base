from datetime import UTC, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.database.base import Base
from app.models.entities import (
    Book,
    BookEdition,
    BookFile,
    BookType,
    Chunk,
    ChunkSource,
    DocumentPage,
    EmbeddingVersion,
    OCRLine,
    ProcessingStatus,
    ReviewStatus,
    VectorIndexRecord,
)
from app.services.derived_content import chunks_requiring_index, revoke_content_for_ocr_change
from app.services.index_quality_gate import VectorIndexingQualityGate
from app.workers.page_indexer import PAGE_SCOPE, chunk_ready_page, pending_pages


@pytest.fixture
async def qa_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


async def seed_provenance(session: AsyncSession):
    book = Book(title="Test", book_type=BookType.GENERAL, language="vi")
    session.add(book)
    await session.flush()
    edition = BookEdition(book_id=book.id, version_label="1")
    session.add(edition)
    await session.flush()
    file = BookFile(
        edition_id=edition.id,
        original_name="x.pdf",
        storage_path="originals/x",
        mime_type="application/pdf",
        size_bytes=1,
        sha256="a" * 64,
    )
    session.add(file)
    await session.flush()
    page = DocumentPage(
        file_id=file.id,
        page_number=1,
        status=ProcessingStatus.COMPLETED,
        review_status=ReviewStatus.VERIFIED,
    )
    session.add(page)
    await session.flush()
    line = OCRLine(
        page_id=page.id,
        line_index=0,
        raw_text="Thận khí",
        normalized_text="Thận khí",
        confidence=0.999,
        polygon=[[0, 0], [10, 0], [10, 10], [0, 10]],
        language="vi",
        ocr_model="mock",
        ocr_model_version="1",
        review_status=ReviewStatus.VERIFIED,
        reading_order=0,
    )
    session.add(line)
    await session.flush()
    chunk = Chunk(
        book_id=book.id,
        edition_id=edition.id,
        title=None,
        content="Thận khí",
        content_type="paragraph",
        language="vi",
        page_start=1,
        page_end=1,
        keywords=[],
        token_count=3,
        content_hash="b" * 64,
        chunking_version="1",
        review_status=ReviewStatus.VERIFIED,
    )
    session.add(chunk)
    await session.flush()
    source = ChunkSource(
        chunk_id=chunk.id, ocr_line_id=line.id, start_offset=0, end_offset=8, polygon=line.polygon
    )
    session.add(source)
    await session.commit()
    return book, line, chunk


@pytest.mark.asyncio
async def test_index_ready_page_before_other_pages_finish(qa_session: AsyncSession) -> None:
    book, line, original = await seed_provenance(qa_session)
    page = await qa_session.get(DocumentPage, line.page_id)
    assert page is not None
    line.review_status = ReviewStatus.UNCERTAIN
    qa_session.add(
        DocumentPage(file_id=page.file_id, page_number=2, status=ProcessingStatus.PROCESSING)
    )
    await qa_session.commit()

    assert [
        (item.id, edition_id) for item, edition_id in await pending_pages(qa_session, book.id)
    ] == [(page.id, original.edition_id)]
    await chunk_ready_page(qa_session, book, page, original.edition_id)
    await qa_session.commit()
    assert await pending_pages(qa_session, book.id) == []
    chunk = await qa_session.scalar(
        select(Chunk).where(Chunk.chunking_version.like(f"{PAGE_SCOPE}%"))
    )
    assert chunk is not None and chunk.page_start == chunk.page_end == 1
    assert chunk.review_status == ReviewStatus.UNCERTAIN
    assert chunk.content == line.raw_text
    assert (await VectorIndexingQualityGate().evaluate(qa_session, chunk)).allowed


@pytest.mark.asyncio
async def test_unverified_chunk_is_allowed_for_indexing(qa_session: AsyncSession) -> None:
    _, _, chunk = await seed_provenance(qa_session)
    chunk.review_status = ReviewStatus.NEEDS_REVIEW
    result = await VectorIndexingQualityGate().evaluate(qa_session, chunk)
    assert result.allowed is True
    assert result.reasons == []


@pytest.mark.asyncio
async def test_empty_or_rejected_chunk_is_still_blocked(qa_session: AsyncSession) -> None:
    _, _, chunk = await seed_provenance(qa_session)
    chunk.content = ""
    chunk.review_status = ReviewStatus.REJECTED
    result = await VectorIndexingQualityGate().evaluate(qa_session, chunk)
    assert result.allowed is False
    assert "Chunk rỗng" in result.reasons
    assert "Chunk đã bị loại" in result.reasons


@pytest.mark.asyncio
async def test_ocr_edit_revokes_chunk_and_marks_vector_stale(qa_session: AsyncSession) -> None:
    _, line, chunk = await seed_provenance(qa_session)
    version = EmbeddingVersion(
        model_name="m", model_revision="1", dimension=3, config_hash="c" * 64, collection_name="c"
    )
    qa_session.add(version)
    await qa_session.flush()
    record = VectorIndexRecord(
        chunk_id=chunk.id,
        embedding_version_id=version.id,
        point_id=chunk.id,
        indexed_content_hash=chunk.content_hash,
        status="INDEXED",
        indexed_at=datetime.now(UTC),
    )
    qa_session.add(record)
    await qa_session.flush()
    await revoke_content_for_ocr_change(qa_session, line.id)
    assert chunk.review_status == ReviewStatus.NEEDS_REVIEW
    assert record.status == "STALE"


@pytest.mark.asyncio
async def test_qdrant_can_be_rebuilt_from_postgres_without_ocr(qa_session: AsyncSession) -> None:
    book, _, chunk = await seed_provenance(qa_session)
    candidates = await chunks_requiring_index(qa_session, book.id)
    assert [item.id for item in candidates] == [chunk.id]


async def test_ocr_attempt_numbers_continue_across_generations(qa_session) -> None:
    from app.models.entities import OCRProcessingAttempt
    from app.workers.tasks import next_attempt_offset

    book = Book(title="Regen", book_type=BookType.GENERAL, language="vi")
    qa_session.add(book)
    await qa_session.flush()
    edition = BookEdition(book_id=book.id, version_label="1")
    qa_session.add(edition)
    await qa_session.flush()
    file = BookFile(
        edition_id=edition.id,
        original_name="r.pdf",
        storage_path="originals/r",
        mime_type="application/pdf",
        size_bytes=1,
        sha256="c" * 64,
    )
    qa_session.add(file)
    await qa_session.flush()
    page = DocumentPage(file_id=file.id, page_number=1)
    qa_session.add(page)
    await qa_session.flush()
    assert await next_attempt_offset(qa_session, page.id) == 0
    for number in (1, 2):
        qa_session.add(
            OCRProcessingAttempt(
                page_id=page.id,
                attempt_number=number,
                provider="PaddleOCRProvider",
                model_name="PP-OCRv5",
                model_version="3.8.0",
                processing_time_ms=1,
                image_reference="pages/x/000001.webp",
            )
        )
    await qa_session.flush()
    offset = await next_attempt_offset(qa_session, page.id)
    assert offset == 2
    qa_session.add(
        OCRProcessingAttempt(
            page_id=page.id,
            attempt_number=offset + 1,
            provider="PaddleOCRProvider",
            model_name="PP-OCRv5",
            model_version="3.8.0",
            processing_time_ms=1,
            image_reference="pages/x/000001.webp",
        )
    )
    await qa_session.commit()
