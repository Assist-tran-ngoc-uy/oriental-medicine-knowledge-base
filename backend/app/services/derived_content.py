import hashlib
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import (
    Chunk,
    ChunkSource,
    IndexStatus,
    OCRLine,
    ReviewStatus,
    VectorIndexRecord,
)


async def revoke_content_for_ocr_change(session: AsyncSession, ocr_line_id: UUID) -> list[UUID]:
    chunks = list(
        (
            await session.scalars(
                select(Chunk)
                .join(ChunkSource, ChunkSource.chunk_id == Chunk.id)
                .where(ChunkSource.ocr_line_id == ocr_line_id)
            )
        ).all()
    )
    for chunk in chunks:
        chunk.review_status = ReviewStatus.NEEDS_REVIEW
        sources = (
            await session.execute(
                select(ChunkSource, OCRLine)
                .join(OCRLine, OCRLine.id == ChunkSource.ocr_line_id)
                .where(ChunkSource.chunk_id == chunk.id, OCRLine.is_current.is_(True))
                .order_by(ChunkSource.start_offset)
            )
        ).all()
        rebuilt: list[str] = []
        offset = 0
        for source, line in sources:
            text = (line.corrected_text or line.normalized_text).strip()
            if not text:
                continue
            source.start_offset = offset
            source.end_offset = offset + len(text)
            rebuilt.append(text)
            offset += len(text) + 1
        new_content = "\n".join(rebuilt)
        new_hash = hashlib.sha256(new_content.encode("utf-8")).hexdigest()
        if new_hash != chunk.content_hash:
            chunk.content = new_content
            chunk.content_hash = new_hash
            chunk.content_version += 1
            chunk.embedding_input_hash = None
        chunk.index_status = IndexStatus.STALE.value
        records = list(
            (
                await session.scalars(
                    select(VectorIndexRecord).where(VectorIndexRecord.chunk_id == chunk.id)
                )
            ).all()
        )
        for record in records:
            record.status = IndexStatus.STALE.value
    return [chunk.id for chunk in chunks]


async def mark_chunk_payload_stale(session: AsyncSession, ocr_line_id: UUID) -> list[UUID]:
    chunks = list(
        (
            await session.scalars(
                select(Chunk)
                .join(ChunkSource, ChunkSource.chunk_id == Chunk.id)
                .where(ChunkSource.ocr_line_id == ocr_line_id)
            )
        ).all()
    )
    for chunk in chunks:
        chunk.index_status = IndexStatus.STALE.value
        records = list(
            (
                await session.scalars(
                    select(VectorIndexRecord).where(VectorIndexRecord.chunk_id == chunk.id)
                )
            ).all()
        )
        for record in records:
            record.status = IndexStatus.STALE.value
    return [chunk.id for chunk in chunks]


async def chunks_requiring_index(session: AsyncSession, book_id: UUID) -> list[Chunk]:
    """PostgreSQL-only recovery source; does not call OCR or trust Qdrant as source of truth."""
    chunks = list(
        (
            await session.scalars(
                select(Chunk).where(
                    Chunk.book_id == book_id,
                    Chunk.review_status.not_in([ReviewStatus.REJECTED, ReviewStatus.SUPERSEDED]),
                    Chunk.index_status.in_(
                        [
                            IndexStatus.PENDING.value,
                            IndexStatus.STALE.value,
                            IndexStatus.FAILED.value,
                        ]
                    ),
                )
            )
        ).all()
    )
    return chunks
