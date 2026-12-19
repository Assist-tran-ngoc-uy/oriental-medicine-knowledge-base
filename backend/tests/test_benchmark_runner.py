from datetime import UTC, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.database.base import Base
from app.models.entities import (
    BenchmarkMetric,
    Book,
    BookEdition,
    BookFile,
    BookType,
    DocumentPage,
    GroundTruthDataset,
    GroundTruthSample,
    OCRLine,
    ProcessingStatus,
    ReviewStatus,
)
from app.services.benchmark_runner import BenchmarkPreconditionError, run_ocr_benchmark


@pytest.fixture
async def session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as db:
        yield db
    await engine.dispose()


async def seed(session, *, locked: bool):
    book = Book(title="Bản thảo", book_type=BookType.HERBAL_MEDICINE, language="vi")
    session.add(book)
    await session.flush()
    edition = BookEdition(book_id=book.id, version_label="1")
    session.add(edition)
    await session.flush()
    file = BookFile(
        edition_id=edition.id,
        original_name="a.pdf",
        storage_path="originals/a",
        mime_type="application/pdf",
        size_bytes=1,
        sha256="b" * 64,
    )
    session.add(file)
    await session.flush()
    pages = []
    for number in (1, 2):
        page = DocumentPage(
            file_id=file.id,
            page_number=number,
            status=ProcessingStatus.COMPLETED,
            review_status=ReviewStatus.RAW,
        )
        session.add(page)
        pages.append(page)
    await session.flush()
    session.add(
        OCRLine(
            page_id=pages[0].id,
            line_index=0,
            raw_text="Hoàng kỳ 12 g",
            normalized_text="Hoàng kỳ 12 g",
            corrected_text="Hoàng kỳ 10 g",
            confidence=0.99,
            polygon=[[0, 0], [1, 0], [1, 1], [0, 1]],
            language="vi",
            ocr_model="PP-OCRv5",
            ocr_model_version="3.8.0",
            reading_order=0,
        )
    )
    dataset = GroundTruthDataset(
        name="gt",
        status="LOCKED" if locked else "DRAFT",
        locked_at=datetime.now(UTC) if locked else None,
    )
    session.add(dataset)
    await session.flush()
    for page in pages:
        session.add(
            GroundTruthSample(
                dataset_id=dataset.id,
                page_id=page.id,
                split="EVALUATION",
                ground_truth_text="Hoàng kỳ 10 g",
                independently_verified=True,
            )
        )
    await session.commit()
    return dataset


async def test_benchmark_requires_locked_dataset(session) -> None:
    dataset = await seed(session, locked=False)
    with pytest.raises(BenchmarkPreconditionError):
        await run_ocr_benchmark(session, dataset.id)


async def test_benchmark_scores_raw_ocr_not_human_correction(session) -> None:
    dataset = await seed(session, locked=True)
    run = await run_ocr_benchmark(session, dataset.id)
    await session.commit()
    metrics = (
        await session.scalars(select(BenchmarkMetric).where(BenchmarkMetric.run_id == run.id))
    ).all()
    samples = [m for m in metrics if m.aggregation == "SAMPLE"]
    assert len(samples) == 8
    numeric = {
        m.dimensions["page_number"]: m.metric_value
        for m in samples
        if m.metric_name == "numeric_accuracy"
    }
    assert numeric == {1: 0.0, 2: 0.0}
    cer_missing = next(
        m.metric_value
        for m in samples
        if m.metric_name == "character_error_rate" and not m.dimensions["ocr_available"]
    )
    assert cer_missing == 1.0
    overall = next(
        m
        for m in metrics
        if m.aggregation == "MEAN"
        and m.metric_name == "terminology_accuracy"
        and m.dimensions["group_by"] == "all"
    )
    assert overall.metric_value is None
    assert overall.dimensions["sample_count"] == 0
    assert run.model_name == "PP-OCRv5"
    assert run.preprocessing_config["split"] == "EVALUATION"
