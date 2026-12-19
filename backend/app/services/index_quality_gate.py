from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import (
    Chunk,
    ChunkSource,
    OCRCriticalField,
    OCRLine,
    OCRValidationIssue,
    ReviewStatus,
)


@dataclass(frozen=True)
class QualityGateResult:
    allowed: bool
    reasons: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ChunkQualityMetadata:
    ocr_confidence: float
    min_ocr_confidence: float
    has_ocr_issues: bool
    has_critical_issues: bool
    issue_count: int


class VectorIndexingQualityGate:
    async def evaluate(self, session: AsyncSession, chunk: Chunk) -> QualityGateResult:
        reasons: list[str] = []
        if not chunk.content.strip():
            reasons.append("Chunk rỗng")
        if chunk.review_status in {ReviewStatus.REJECTED, ReviewStatus.SUPERSEDED}:
            reasons.append("Chunk đã bị loại")
        sources = (
            await session.execute(
                select(ChunkSource, OCRLine)
                .join(OCRLine, OCRLine.id == ChunkSource.ocr_line_id)
                .where(ChunkSource.chunk_id == chunk.id)
            )
        ).all()
        if not sources:
            reasons.append("Chunk không có source span")
        for source, line in sources:
            if not line.is_current:
                reasons.append(f"Dòng nguồn {line.id} đã superseded")
            if not source.polygon or len(source.polygon) < 4:
                reasons.append(f"Dòng nguồn {line.id} không có bounding box hợp lệ")
            if (
                source.start_offset < 0
                or source.end_offset <= source.start_offset
                or source.end_offset > len(chunk.content)
            ):
                reasons.append(f"Source span {source.id} không khớp nội dung")
        return QualityGateResult(not reasons, list(dict.fromkeys(reasons)))

    async def metadata(self, session: AsyncSession, chunk: Chunk) -> ChunkQualityMetadata:
        lines = list(
            (
                await session.scalars(
                    select(OCRLine)
                    .join(ChunkSource, ChunkSource.ocr_line_id == OCRLine.id)
                    .where(ChunkSource.chunk_id == chunk.id)
                )
            ).all()
        )
        confidences = [line.confidence for line in lines]
        issue_count = int(
            await session.scalar(
                select(func.count())
                .select_from(OCRValidationIssue)
                .join(OCRLine, OCRLine.id == OCRValidationIssue.ocr_line_id)
                .join(ChunkSource, ChunkSource.ocr_line_id == OCRLine.id)
                .where(
                    ChunkSource.chunk_id == chunk.id,
                    OCRValidationIssue.resolved.is_(False),
                )
            )
            or 0
        )
        critical_count = int(
            await session.scalar(
                select(func.count())
                .select_from(OCRCriticalField)
                .join(OCRLine, OCRLine.id == OCRCriticalField.ocr_line_id)
                .join(ChunkSource, ChunkSource.ocr_line_id == OCRLine.id)
                .where(ChunkSource.chunk_id == chunk.id, OCRCriticalField.verified.is_(False))
            )
            or 0
        )
        return ChunkQualityMetadata(
            ocr_confidence=sum(confidences) / len(confidences) if confidences else 0.0,
            min_ocr_confidence=min(confidences, default=0.0),
            has_ocr_issues=issue_count > 0,
            has_critical_issues=critical_count > 0,
            issue_count=issue_count + critical_count,
        )
