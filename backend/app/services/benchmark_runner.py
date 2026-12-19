from collections import defaultdict
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import (
    BenchmarkMetric,
    BenchmarkRun,
    Book,
    BookEdition,
    BookFile,
    DocumentPage,
    GroundTruthDataset,
    GroundTruthSample,
    OCRLine,
    TerminologyEntry,
)
from app.services.benchmark import calculate_ocr_metrics
from app.services.ocr_comparison import HAN_RE

METRIC_NAMES = (
    "character_error_rate",
    "word_error_rate",
    "numeric_accuracy",
    "terminology_accuracy",
)
GROUP_DIMENSIONS = ("book_type", "contains_han", "ocr_available")
PREDICTION_SOURCE = "ocr_lines.normalized_text (current generation, reading_order)"


class BenchmarkPreconditionError(ValueError):
    pass


async def _latest_samples(
    session: AsyncSession, dataset_id: UUID, split: str
) -> list[GroundTruthSample]:
    latest = (
        select(GroundTruthSample.page_id, func.max(GroundTruthSample.version).label("version"))
        .where(GroundTruthSample.dataset_id == dataset_id)
        .group_by(GroundTruthSample.page_id)
        .subquery()
    )
    rows = await session.scalars(
        select(GroundTruthSample)
        .join(
            latest,
            (GroundTruthSample.page_id == latest.c.page_id)
            & (GroundTruthSample.version == latest.c.version),
        )
        .where(
            GroundTruthSample.dataset_id == dataset_id,
            GroundTruthSample.independently_verified.is_(True),
            GroundTruthSample.split == split,
        )
        .order_by(GroundTruthSample.page_id)
    )
    return list(rows.all())


async def _verified_terms(session: AsyncSession) -> list[str]:
    entries = (
        await session.scalars(select(TerminologyEntry).where(TerminologyEntry.verified.is_(True)))
    ).all()
    terms: set[str] = set()
    for entry in entries:
        terms.add(entry.canonical_name)
        if entry.hanzi:
            terms.add(entry.hanzi)
    return sorted(terms)


def _mean(values: list[float | None]) -> tuple[float | None, int]:
    present = [value for value in values if value is not None]
    return (sum(present) / len(present), len(present)) if present else (None, 0)


async def run_ocr_benchmark(
    session: AsyncSession, dataset_id: UUID, split: str = "EVALUATION", note: str | None = None
) -> BenchmarkRun:
    """Score stored OCR output against locked Ground Truth. Never runs a model, never invents."""
    dataset = await session.get(GroundTruthDataset, dataset_id)
    if dataset is None:
        raise LookupError("Không tìm thấy bộ Ground Truth")
    if dataset.status != "LOCKED":
        raise BenchmarkPreconditionError("Chỉ chạy benchmark trên bộ Ground Truth đã khóa")
    samples = await _latest_samples(session, dataset_id, split)
    if not samples:
        raise BenchmarkPreconditionError(f"Không có mẫu {split} đã xác minh độc lập")
    terms = await _verified_terms(session)

    started_at = datetime.now(UTC)
    sample_rows: list[tuple[GroundTruthSample, dict[str, Any], dict[str, float | None]]] = []
    models: set[str] = set()
    versions: set[str] = set()
    for sample in samples:
        page_info = (
            await session.execute(
                select(DocumentPage, Book)
                .join(BookFile, BookFile.id == DocumentPage.file_id)
                .join(BookEdition, BookEdition.id == BookFile.edition_id)
                .join(Book, Book.id == BookEdition.book_id)
                .where(DocumentPage.id == sample.page_id)
            )
        ).first()
        lines = list(
            (
                await session.scalars(
                    select(OCRLine)
                    .where(OCRLine.page_id == sample.page_id, OCRLine.is_current.is_(True))
                    .order_by(OCRLine.reading_order)
                )
            ).all()
        )
        prediction = "\n".join(line.normalized_text for line in lines)
        metrics = asdict(calculate_ocr_metrics(prediction, sample.ground_truth_text, terms))
        line_models = sorted({line.ocr_model for line in lines})
        models.update(line_models)
        versions.update(line.ocr_model_version for line in lines)
        page, book = page_info if page_info else (None, None)
        dimensions = {
            "split": split,
            "page_id": str(sample.page_id),
            "page_number": page.page_number if page else None,
            "book_id": str(book.id) if book else None,
            "book_type": book.book_type.value if book else None,
            "languages": sorted({line.language for line in lines}),
            "ocr_models": line_models,
            "line_count": len(lines),
            "ocr_available": bool(lines),
            "contains_han": bool(HAN_RE.search(sample.ground_truth_text)),
            "ground_truth_version": sample.version,
        }
        sample_rows.append((sample, dimensions, metrics))

    run = BenchmarkRun(
        dataset_id=dataset.id,
        model_name=", ".join(sorted(models)) or "no-ocr-output",
        model_version=", ".join(sorted(versions)) or "n/a",
        preprocessing_config={
            "split": split,
            "prediction_source": PREDICTION_SOURCE,
            "terminology_terms": len(terms),
            "note": note,
        },
        status="RUNNING",
        started_at=started_at,
    )
    session.add(run)
    await session.flush()

    for sample, dimensions, metrics in sample_rows:
        for name in METRIC_NAMES:
            session.add(
                BenchmarkMetric(
                    run_id=run.id,
                    sample_id=sample.id,
                    metric_name=name,
                    metric_value=metrics[name],
                    aggregation="SAMPLE",
                    dimensions=dimensions,
                )
            )

    for name in METRIC_NAMES:
        value, count = _mean([metrics[name] for _, _, metrics in sample_rows])
        session.add(
            BenchmarkMetric(
                run_id=run.id,
                metric_name=name,
                metric_value=value,
                aggregation="MEAN",
                dimensions={"group_by": "all", "sample_count": count, "split": split},
            )
        )
        for dimension in GROUP_DIMENSIONS:
            groups: dict[Any, list[float | None]] = defaultdict(list)
            for _, dimensions, metrics in sample_rows:
                groups[dimensions[dimension]].append(metrics[name])
            for group_value, values in sorted(groups.items(), key=lambda item: str(item[0])):
                group_mean, group_count = _mean(values)
                session.add(
                    BenchmarkMetric(
                        run_id=run.id,
                        metric_name=name,
                        metric_value=group_mean,
                        aggregation="MEAN",
                        dimensions={
                            "group_by": dimension,
                            "value": group_value,
                            "sample_count": group_count,
                            "split": split,
                        },
                    )
                )

    run.status = "COMPLETED"
    run.finished_at = datetime.now(UTC)
    await session.flush()
    return run
