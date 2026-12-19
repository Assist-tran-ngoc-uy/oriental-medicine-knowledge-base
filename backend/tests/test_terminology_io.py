import json
import os

os.environ["APP_ENV"] = "development"
os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///:memory:"
os.environ["STORAGE_ROOT"] = "./.test-storage"
os.environ["BOOTSTRAP_ADMIN_EMAIL"] = "admin@test.local"
os.environ["BOOTSTRAP_ADMIN_PASSWORD"] = "test-password-123"  # noqa: S105

import pytest  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402

from app.database.base import Base  # noqa: E402
from app.models.entities import TerminologyEntry  # noqa: E402
from app.services.terminology_io import (  # noqa: E402
    TerminologyFormatError,
    export_terminology,
    import_terminology,
    parse_terminology_file,
    rows_to_csv,
)


@pytest.fixture
async def session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as db:
        yield db
    await engine.dispose()


def test_csv_roundtrip_escapes_formulas_and_keeps_unicode() -> None:
    rows = [
        {
            "canonical_name": "Hoàng kỳ",
            "hanzi": "黃芪",
            "pronunciation": None,
            "term_type": "HERB",
            "description": '=HYPERLINK("x")',
            "source": None,
            "aliases": ["Bắc kỳ", "Miên kỳ"],
            "verified": True,
        }
    ]
    text = rows_to_csv(rows)
    assert "'=HYPERLINK" in text
    parsed = parse_terminology_file(text.encode("utf-8"), "terms.csv")
    assert parsed[0]["description"] == '=HYPERLINK("x")'
    assert parsed[0]["hanzi"] == "黃芪"
    assert parsed[0]["aliases"] == ["Bắc kỳ", "Miên kỳ"]


def test_parse_rejects_unknown_format_and_missing_columns() -> None:
    with pytest.raises(TerminologyFormatError):
        parse_terminology_file(b"x", "terms.xlsx")
    with pytest.raises(TerminologyFormatError):
        parse_terminology_file("hanzi\n黃芪\n".encode(), "terms.csv")


async def test_import_never_auto_verifies_and_reports_duplicates(session) -> None:
    rows = parse_terminology_file(
        json.dumps(
            {
                "items": [
                    {"canonical_name": "Thận", "term_type": "ORGAN", "verified": True},
                    {"canonical_name": "thận", "term_type": "organ"},
                ]
            }
        ).encode(),
        "terms.json",
    )
    report = await import_terminology(session, rows, dry_run=False)
    assert report.created == 1
    assert report.errors == [{"row": 2, "message": "Trùng với dòng 1 trong cùng tệp"}]
    await session.rollback()

    report = await import_terminology(session, rows[:1], dry_run=False)
    await session.commit()
    exported = await export_terminology(session)
    assert exported[0]["verified"] is False


async def test_import_does_not_overwrite_verified_entry(session) -> None:
    session.add(
        TerminologyEntry(
            canonical_name="Phụ tử",
            hanzi="附子",
            term_type="HERB",
            description="Độc",
            verified=True,
        )
    )
    await session.commit()
    rows = [
        {"canonical_name": "Phụ tử", "hanzi": "附子", "term_type": "HERB", "description": "Lành"}
    ]
    report = await import_terminology(session, rows, dry_run=False)
    assert report.updated == 0
    assert len(report.errors) == 1
    await session.rollback()
    exported = await export_terminology(session)
    assert exported[0]["description"] == "Độc"


async def test_import_dry_run_counts_without_writing(session) -> None:
    rows = [{"canonical_name": "Cam thảo", "hanzi": "甘草", "term_type": "HERB"}]
    report = await import_terminology(session, rows, dry_run=True)
    assert report.created == 1
    await session.rollback()
    assert await export_terminology(session) == []
    await import_terminology(session, rows, dry_run=False)
    await session.commit()
    again = await import_terminology(session, rows, dry_run=True)
    assert (again.created, again.updated, again.unchanged) == (0, 0, 1)
