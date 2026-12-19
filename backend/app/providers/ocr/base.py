from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class OCRResultLine:
    text: str
    confidence: float
    polygon: list[list[float]]
    language: str
    model_name: str
    model_version: str


class OCRProvider(ABC):
    @abstractmethod
    def recognize(self, image_path: Path, profile: str) -> list[OCRResultLine]:
        raise NotImplementedError
