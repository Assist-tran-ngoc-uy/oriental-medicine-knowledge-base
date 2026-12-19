from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from pathlib import Path


class StorageProvider(ABC):
    @abstractmethod
    async def save_stream(
        self, stream: AsyncIterator[bytes], suffix: str, max_bytes: int
    ) -> tuple[Path, str, int]:
        raise NotImplementedError

    @abstractmethod
    def resolve(self, relative_path: str) -> Path:
        raise NotImplementedError
