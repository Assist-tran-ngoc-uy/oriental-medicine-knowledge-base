import re
import unicodedata
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

import pypdfium2 as pdfium
from PIL import Image
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import (
    BookFile,
    DocumentBlock,
    DocumentPage,
    OCRLine,
    ProcessingStatus,
    ReviewStatus,
)

REPLACEMENT_CHARACTER = "\ufffd"


def publish_page_image(image: Image.Image, destination: Path) -> None:
    """Publish a complete image in one operation so OCR never observes a partial write."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent, prefix=".render-") as directory:
        temporary = Path(directory) / destination.name
        with temporary.open("wb") as output:
            image.save(output, format="WEBP", lossless=True, method=4)
        temporary.replace(destination)


@dataclass(frozen=True)
class TextLayerLine:
    text: str
    polygon: list[list[float]]


@dataclass(frozen=True)
class PageExtraction:
    page_number: int
    image_path: str
    width: int
    height: int
    text: str
    quality: float
    render_scale: float
    text_lines: tuple[TextLayerLine, ...] = ()


def unicode_text_quality(text: str) -> float:
    if not text.strip():
        return 0.0
    printable = sum(character.isprintable() for character in text)
    bad = text.count(REPLACEMENT_CHARACTER) + len(re.findall(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", text))
    normalized = unicodedata.normalize("NFC", text)
    wordlike = sum(character.isalnum() or character.isspace() for character in normalized)
    return max(0.0, min(1.0, (printable + wordlike - bad * 4) / (2 * len(text))))


class PDFPageExtractor:
    def __init__(self, storage_root: Path, dpi: int = 300, max_pixels: int = 80_000_000) -> None:
        self.storage_root = storage_root
        self.dpi = dpi
        self.max_pixels = max_pixels

    def page_count(self, pdf_path: Path) -> int:
        document = pdfium.PdfDocument(pdf_path)
        try:
            return len(document)
        finally:
            document.close()

    def extract_page(self, pdf_path: Path, file_id: UUID, page_index: int) -> PageExtraction:
        document = pdfium.PdfDocument(pdf_path)
        try:
            page = document[page_index]
            try:
                width_pt, height_pt = page.get_size()
                scale = self.dpi / 72
                estimated_pixels = int(width_pt * scale) * int(height_pt * scale)
                if estimated_pixels > self.max_pixels:
                    scale *= (self.max_pixels / estimated_pixels) ** 0.5
                bitmap = page.render(scale=scale, rotation=0)
                image = bitmap.to_pil()
                relative = Path("pages") / str(file_id) / f"{page_index + 1:06d}.webp"
                destination = self.storage_root / relative
                publish_page_image(image, destination)
                text_page = page.get_textpage()
                try:
                    text = text_page.get_text_range()
                    text_lines = self._text_lines(text_page, height_pt, scale)
                finally:
                    text_page.close()
                return PageExtraction(
                    page_number=page_index + 1,
                    image_path=relative.as_posix(),
                    width=image.width,
                    height=image.height,
                    text=text,
                    quality=unicode_text_quality(text),
                    render_scale=scale,
                    text_lines=text_lines,
                )
            finally:
                page.close()
        finally:
            document.close()

    @staticmethod
    def _text_lines(text_page: object, height_pt: float, scale: float) -> tuple[TextLayerLine, ...]:
        lines: list[TextLayerLine] = []
        characters: list[str] = []
        boxes: list[tuple[float, float, float, float]] = []

        def flush() -> None:
            text = "".join(characters).strip()
            if text and boxes:
                left = min(box[0] for box in boxes) * scale
                right = max(box[2] for box in boxes) * scale
                top = (height_pt - max(box[3] for box in boxes)) * scale
                bottom = (height_pt - min(box[1] for box in boxes)) * scale
                lines.append(
                    TextLayerLine(
                        text=text,
                        polygon=[[left, top], [right, top], [right, bottom], [left, bottom]],
                    )
                )
            characters.clear()
            boxes.clear()

        count = text_page.count_chars()  # type: ignore[attr-defined]
        for index in range(count):
            character = text_page.get_text_range(index, 1)  # type: ignore[attr-defined]
            if character in {"\r", "\n", "\r\n"}:
                flush()
                continue
            try:
                box = text_page.get_charbox(index, loose=True)  # type: ignore[attr-defined]
            except Exception:  # noqa: S112 - malformed PDF chars must not abort the page
                continue
            if character:
                characters.append(character)
                boxes.append(box)
        flush()
        return tuple(lines)


async def persist_extracted_page(
    session: AsyncSession, file: BookFile, extraction: PageExtraction, dpi: int
) -> DocumentPage:
    existing = await session.scalar(
        select(DocumentPage).where(
            DocumentPage.file_id == file.id, DocumentPage.page_number == extraction.page_number
        )
    )
    page = existing or DocumentPage(file_id=file.id, page_number=extraction.page_number)
    page.image_path = extraction.image_path
    page.original_width = extraction.width
    page.original_height = extraction.height
    page.dpi = dpi
    page.transform = {"pdf_points_to_pixels": extraction.render_scale, "rotation": 0}
    page.extracted_text = extraction.text or None
    page.text_quality_score = extraction.quality
    page.status = (
        ProcessingStatus.REVIEW_REQUIRED
        if extraction.quality < 0.85
        else ProcessingStatus.COMPLETED
    )
    session.add(page)
    await session.flush()
    if extraction.quality >= 0.85 and extraction.text_lines:
        await persist_text_layer_lines(session, page, extraction)
    return page


async def persist_text_layer_lines(
    session: AsyncSession, page: DocumentPage, extraction: PageExtraction
) -> None:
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
    current = list(
        (
            await session.scalars(
                select(OCRLine).where(OCRLine.page_id == page.id, OCRLine.is_current.is_(True))
            )
        ).all()
    )
    for old_line in current:
        old_line.is_current = False
        old_line.review_status = ReviewStatus.SUPERSEDED
    blocks = {
        block.reading_order: block
        for block in (
            await session.scalars(select(DocumentBlock).where(DocumentBlock.page_id == page.id))
        ).all()
    }
    for index, extracted in enumerate(extraction.text_lines):
        block = blocks.get(index)
        if block is None:
            block = DocumentBlock(
                page_id=page.id,
                block_type="TEXT_LAYER_LINE",
                reading_order=index,
                polygon=extracted.polygon,
                confidence=extraction.quality,
            )
            session.add(block)
            await session.flush()
        else:
            block.polygon = extracted.polygon
            block.confidence = extraction.quality
        session.add(
            OCRLine(
                page_id=page.id,
                block_id=block.id,
                line_index=index,
                raw_text=extracted.text,
                normalized_text=unicodedata.normalize("NFC", extracted.text).strip(),
                confidence=extraction.quality,
                polygon=extracted.polygon,
                language="zh" if re.search(r"[\u3400-\u9fff]", extracted.text) else "vi",
                ocr_model="PDF_TEXT_LAYER",
                ocr_model_version=version("pypdfium2"),
                review_status=ReviewStatus.UNREVIEWED,
                reading_order=index,
                generation=generation,
                is_current=True,
            )
        )
    page.review_status = ReviewStatus.UNREVIEWED
    page.issue_count = 0


def image_to_page(image_path: Path, storage_root: Path, file_id: UUID) -> PageExtraction:
    with Image.open(image_path) as image:
        image.load()
        relative = Path("pages") / str(file_id) / "000001.webp"
        destination = storage_root / relative
        publish_page_image(image, destination)
        return PageExtraction(1, relative.as_posix(), image.width, image.height, "", 0.0, 1.0)
