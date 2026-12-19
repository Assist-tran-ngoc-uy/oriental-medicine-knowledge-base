from app.providers.chunking.base import SourceText
from app.providers.chunking.strategies import ClassicalMedicineChunker


def test_classical_chunk_retains_original_line_ids_and_text_spans() -> None:
    result = ClassicalMedicineChunker().chunk(
        [
            SourceText("Thiên thứ nhất", 1, "heading"),
            SourceText("  Dòng một  \nDòng hai", 1, "original-a"),
            SourceText("黃帝內經", 2, "original-b"),
        ]
    )
    assert len(result) == 1
    chunk = result[0]
    assert chunk.title == "Thiên thứ nhất"
    assert chunk.source_ids == ["original-a", "original-b"]
    assert [(key, chunk.content[start:end]) for key, start, end in chunk.source_spans] == [
        ("original-a", "Dòng một"),
        ("original-a", "Dòng hai"),
        ("original-b", "黃帝內經"),
    ]
