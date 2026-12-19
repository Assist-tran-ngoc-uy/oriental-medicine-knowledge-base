import hashlib
import os
import shutil
from collections.abc import AsyncIterator
from pathlib import Path
from uuid import uuid4

from app.providers.storage.base import StorageProvider


class LocalStorageProvider(StorageProvider):
    def __init__(self, root: Path, min_free_bytes: int = 0) -> None:
        self.root = root.resolve()
        self.originals = self.root / "originals"
        self.temporary = self.root / "temporary"
        self.min_free_bytes = min_free_bytes
        self.originals.mkdir(parents=True, exist_ok=True)
        self.temporary.mkdir(parents=True, exist_ok=True)

    async def save_stream(
        self, stream: AsyncIterator[bytes], suffix: str, max_bytes: int
    ) -> tuple[Path, str, int]:
        free = shutil.disk_usage(self.root).free
        if free < self.min_free_bytes:
            raise OSError("Không đủ dung lượng trống an toàn để nhận tệp")
        temp_path = self.temporary / f"{uuid4().hex}.part"
        digest = hashlib.sha256()
        size = 0
        try:
            with temp_path.open("xb") as output:
                async for chunk in stream:
                    size += len(chunk)
                    if size > max_bytes:
                        raise ValueError("Tệp vượt quá dung lượng cho phép")
                    digest.update(chunk)
                    output.write(chunk)
            sha256 = digest.hexdigest()
            relative = Path("originals") / sha256[:2] / f"{sha256}{suffix.lower()}"
            destination = self.root / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            if destination.exists():
                temp_path.unlink()
            else:
                os.replace(temp_path, destination)
            return relative, sha256, size
        except Exception:
            temp_path.unlink(missing_ok=True)
            raise

    def resolve(self, relative_path: str) -> Path:
        candidate = (self.root / relative_path).resolve()
        if self.root not in candidate.parents and candidate != self.root:
            raise ValueError("Đường dẫn lưu trữ không hợp lệ")
        return candidate
