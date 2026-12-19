from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class SourceText:
    text: str
    page_number: int
    source_id: str


@dataclass(frozen=True)
class ChunkDraft:
    title: str | None
    content: str
    content_type: str
    page_start: int
    page_end: int
    source_ids: list[str]
    parent_key: str | None = None
    speaker: str | None = None
    source_spans: tuple[tuple[str, int, int], ...] = ()


class ChunkingStrategy(ABC):
    @abstractmethod
    def chunk(self, sources: list[SourceText]) -> list[ChunkDraft]:
        raise NotImplementedError
