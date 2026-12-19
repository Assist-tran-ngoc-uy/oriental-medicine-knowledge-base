from abc import ABC, abstractmethod
from typing import Any
from uuid import UUID

from app.providers.embedding.base import HybridEmbedding


class VectorStore(ABC):
    @abstractmethod
    def ensure_collection(self, dimension: int) -> None:
        raise NotImplementedError

    @abstractmethod
    def upsert(self, point_id: UUID, embedding: HybridEmbedding, payload: dict[str, Any]) -> None:
        raise NotImplementedError

    @abstractmethod
    def hybrid_search(
        self, embedding: HybridEmbedding, limit: int, filters: dict[str, Any]
    ) -> list[tuple[UUID, float, dict[str, Any]]]:
        raise NotImplementedError
