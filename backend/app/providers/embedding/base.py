from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class HybridEmbedding:
    dense: list[float]
    sparse_indices: list[int]
    sparse_values: list[float]


class EmbeddingProvider(ABC):
    @property
    @abstractmethod
    def dimension(self) -> int:
        raise NotImplementedError

    @abstractmethod
    def encode(self, texts: list[str]) -> list[HybridEmbedding]:
        raise NotImplementedError
