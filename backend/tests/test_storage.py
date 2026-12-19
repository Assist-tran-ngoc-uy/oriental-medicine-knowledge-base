from collections.abc import AsyncIterator

import pytest

from app.providers.storage.local import LocalStorageProvider


@pytest.mark.asyncio
async def test_stream_storage_hashes_and_deduplicates(tmp_path) -> None:
    provider = LocalStorageProvider(tmp_path)

    async def stream() -> AsyncIterator[bytes]:
        yield b"abc"
        yield b"123"

    first = await provider.save_stream(stream(), ".bin", 1024)
    second = await provider.save_stream(stream(), ".bin", 1024)
    assert first[1:] == second[1:]
    assert first[0] == second[0]
    assert provider.resolve(first[0].as_posix()).read_bytes() == b"abc123"


@pytest.mark.asyncio
async def test_stream_storage_enforces_limit(tmp_path) -> None:
    provider = LocalStorageProvider(tmp_path)

    async def stream() -> AsyncIterator[bytes]:
        yield b"too large"

    with pytest.raises(ValueError, match="dung lượng"):
        await provider.save_stream(stream(), ".bin", 2)
