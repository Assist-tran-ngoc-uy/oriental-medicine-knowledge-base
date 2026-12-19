from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import (
    Book,
    BookEdition,
    BookFile,
    DocumentPage,
    OCRLine,
    ReviewStatus,
)

ExportMode = Literal["all", "verified", "raw"]


@dataclass(frozen=True)
class ExportLine:
    page_number: int
    line_index: int
    text: str
    raw_text: str
    confidence: float
    review_status: str
    polygon: list[list[float]]


async def collect_book_export(
    session: AsyncSession,
    book_id: UUID,
    page_start: int | None,
    page_end: int | None,
    mode: ExportMode,
) -> tuple[Book, list[ExportLine]]:
    book = await session.get(Book, book_id)
    if book is None:
        raise LookupError("Không tìm thấy sách")
    statement = (
        select(OCRLine, DocumentPage)
        .join(DocumentPage, DocumentPage.id == OCRLine.page_id)
        .join(BookFile, BookFile.id == DocumentPage.file_id)
        .join(BookEdition, BookEdition.id == BookFile.edition_id)
        .where(
            BookEdition.book_id == book_id,
            OCRLine.is_current.is_(True),
            OCRLine.review_status.not_in([ReviewStatus.REJECTED, ReviewStatus.SUPERSEDED]),
        )
        .order_by(DocumentPage.page_number, OCRLine.reading_order)
    )
    if page_start is not None:
        statement = statement.where(DocumentPage.page_number >= page_start)
    if page_end is not None:
        statement = statement.where(DocumentPage.page_number <= page_end)
    if mode == "verified":
        statement = statement.where(OCRLine.review_status == ReviewStatus.VERIFIED)
    rows = (await session.execute(statement)).all()
    return book, [
        ExportLine(
            page_number=page.page_number,
            line_index=line.line_index,
            text=(
                line.raw_text
                if mode == "raw"
                else line.corrected_text or line.normalized_text or line.raw_text
            ),
            raw_text=line.raw_text,
            confidence=line.confidence,
            review_status=line.review_status.value,
            polygon=line.polygon,
        )
        for line, page in rows
    ]


def export_txt(title: str, lines: list[ExportLine], include_labels: bool) -> str:
    output = [title, "=" * len(title), ""]
    current_page: int | None = None
    for line in lines:
        if line.page_number != current_page:
            current_page = line.page_number
            output.extend([f"--- Trang {current_page} ---", ""])
        label = f"[{line.review_status}] " if include_labels else ""
        output.append(f"{label}{line.text}")
    return "\n".join(output).rstrip() + "\n"


def export_markdown(title: str, lines: list[ExportLine], include_labels: bool) -> str:
    output = [f"# {title}", ""]
    current_page: int | None = None
    for line in lines:
        if line.page_number != current_page:
            current_page = line.page_number
            output.extend([f"## Trang {current_page}", ""])
        label = (
            f"> **{line.review_status}** · confidence `{line.confidence:.4f}`  \n"
            if include_labels
            else ""
        )
        output.append(f"{label}{line.text}")
        output.append("")
    return "\n".join(output).rstrip() + "\n"
