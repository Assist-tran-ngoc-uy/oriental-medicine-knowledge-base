import re
from collections.abc import Callable

from app.models.entities import BookType
from app.providers.chunking.base import ChunkDraft, ChunkingStrategy, SourceText


def _estimate_tokens(text: str) -> int:
    return max(1, len(text) // 3)


class GenericSemanticChunker(ChunkingStrategy):
    def __init__(self, target_tokens: int = 300, max_tokens: int = 450) -> None:
        self.target_tokens = target_tokens
        self.max_tokens = max_tokens

    def chunk(self, sources: list[SourceText]) -> list[ChunkDraft]:
        chunks: list[ChunkDraft] = []
        buffer: list[SourceText] = []
        for source in sources:
            paragraphs = [
                item.strip() for item in re.split(r"\n\s*\n", source.text) if item.strip()
            ]
            for paragraph in paragraphs:
                candidate = SourceText(paragraph, source.page_number, source.source_id)
                current_tokens = _estimate_tokens("\n\n".join(item.text for item in buffer))
                if buffer and current_tokens + _estimate_tokens(paragraph) > self.max_tokens:
                    chunks.append(self._make_chunk(buffer))
                    buffer = []
                buffer.append(candidate)
                if (
                    _estimate_tokens("\n\n".join(item.text for item in buffer))
                    >= self.target_tokens
                ):
                    chunks.append(self._make_chunk(buffer))
                    buffer = []
        if buffer:
            chunks.append(self._make_chunk(buffer))
        return chunks

    @staticmethod
    def _make_chunk(items: list[SourceText]) -> ChunkDraft:
        offset = 0
        spans = []
        for item in items:
            end = offset + len(item.text)
            spans.append((item.source_id, offset, end))
            offset = end + 2  # Paragraph separator length.
        return ChunkDraft(
            title=None,
            content="\n\n".join(item.text for item in items),
            content_type="paragraph",
            page_start=min(item.page_number for item in items),
            page_end=max(item.page_number for item in items),
            source_ids=list(dict.fromkeys(item.source_id for item in items)),
            source_spans=tuple(spans),
        )


class HeadingAwareChunker(GenericSemanticChunker):
    heading_pattern: re.Pattern[str]
    content_type = "section"

    def chunk(self, sources: list[SourceText]) -> list[ChunkDraft]:
        expanded: list[SourceText] = []
        original_ids: dict[str, str] = {}
        titles: dict[str, str] = {}
        current_title: str | None = None
        for source in sources:
            for line in source.text.splitlines():
                stripped = line.strip()
                if not stripped:
                    continue
                if self.heading_pattern.match(stripped):
                    current_title = stripped
                    continue
                key = f"{source.source_id}:{len(expanded)}"
                original_ids[key] = source.source_id
                if current_title:
                    titles[key] = current_title
                expanded.append(SourceText(stripped, source.page_number, key))
        drafts = super().chunk(expanded)
        return [
            ChunkDraft(
                title=titles.get(draft.source_ids[0]),
                content=draft.content,
                content_type=self.content_type,
                page_start=draft.page_start,
                page_end=draft.page_end,
                source_ids=list(dict.fromkeys(original_ids[key] for key in draft.source_ids)),
                parent_key=titles.get(draft.source_ids[0]),
                source_spans=tuple(
                    (original_ids[key], start, end) for key, start, end in draft.source_spans
                ),
            )
            for draft in drafts
        ]


class ClassicalMedicineChunker(HeadingAwareChunker):
    heading_pattern = re.compile(r"^(?:THIÊN|Thiên|第).{1,100}")
    content_type = "dialogue"

    def chunk(self, sources: list[SourceText]) -> list[ChunkDraft]:
        drafts = super().chunk(sources)
        result: list[ChunkDraft] = []
        speaker_pattern = re.compile(
            r"^(Hoàng Đế|Kỳ Bá|黃帝|岐伯)\s*(?:hỏi|đáp|曰|:)?", re.IGNORECASE
        )
        for draft in drafts:
            match = speaker_pattern.match(draft.content)
            result.append(
                ChunkDraft(**{**draft.__dict__, "speaker": match.group(1) if match else None})
            )
        return result


class DictionaryChunker(HeadingAwareChunker):
    heading_pattern = re.compile(r"^(?:\d+[.)]\s*)?[A-ZÀ-Ỹ一-龯][^.!?]{0,80}$")
    content_type = "dictionary_entry"


class HerbalMedicineChunker(HeadingAwareChunker):
    heading_pattern = re.compile(
        r"^(?:DƯỢC LIỆU|Tên gọi|Tính vị|Quy kinh|Công dụng|Chủ trị|Liều lượng|Kiêng kỵ)",
        re.IGNORECASE,
    )
    content_type = "herb"


class PrescriptionChunker(HeadingAwareChunker):
    heading_pattern = re.compile(
        r"^(?:BÀI THUỐC|Thành phần|Cách dùng|Công dụng|Chủ trị|Chống chỉ định|Nguồn gốc)",
        re.IGNORECASE,
    )
    content_type = "prescription"


class AcupunctureChunker(HeadingAwareChunker):
    heading_pattern = re.compile(r"^(?:HUYỆT|Vị trí|Chủ trị|Cách châm)", re.IGNORECASE)
    content_type = "acupoint"


class MedicalCaseChunker(HeadingAwareChunker):
    heading_pattern = re.compile(r"^(?:Y ÁN|Bệnh nhân|Chẩn đoán|Điều trị)", re.IGNORECASE)
    content_type = "medical_case"


STRATEGIES: dict[BookType, Callable[[], ChunkingStrategy]] = {
    BookType.CLASSICAL_MEDICINE: ClassicalMedicineChunker,
    BookType.DICTIONARY: DictionaryChunker,
    BookType.HERBAL_MEDICINE: HerbalMedicineChunker,
    BookType.PRESCRIPTION: PrescriptionChunker,
    BookType.ACUPUNCTURE: AcupunctureChunker,
    BookType.MEDICAL_CASE: MedicalCaseChunker,
}


def strategy_for_book_type(book_type: BookType) -> ChunkingStrategy:
    return STRATEGIES.get(book_type, GenericSemanticChunker)()
