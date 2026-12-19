import pytest

from app.models.entities import BookType
from app.providers.chunking import strategy_for_book_type
from app.providers.chunking.base import SourceText


@pytest.mark.parametrize(
    "book_type",
    [BookType.GENERAL, BookType.CLASSICAL_MEDICINE, BookType.DICTIONARY, BookType.PRESCRIPTION],
)
def test_chunking_does_not_invent_content(book_type: BookType) -> None:
    sources = [
        SourceText("Thiên 1 - Thượng Cổ Thiên Chân Luận", 1, "a"),
        SourceText("Hoàng Đế hỏi: Thận khí là gì?", 1, "b"),
        SourceText("Kỳ Bá đáp: Thận khí thịnh thì thân thể khỏe mạnh.", 2, "c"),
    ]
    chunks = strategy_for_book_type(book_type).chunk(sources)
    output = "\n".join(chunk.content for chunk in chunks)
    for chunk in chunks:
        assert chunk.page_start <= chunk.page_end
        assert chunk.content.strip()
    for phrase in ("Thận khí là gì", "Thận khí thịnh"):
        assert phrase in output


def test_generic_chunk_can_cross_page_boundary() -> None:
    sources = [SourceText("Đoạn đầu.", 10, "a"), SourceText("Đoạn tiếp theo.", 11, "b")]
    chunks = strategy_for_book_type(BookType.GENERAL).chunk(sources)
    assert len(chunks) == 1
    assert chunks[0].page_start == 10
    assert chunks[0].page_end == 11
