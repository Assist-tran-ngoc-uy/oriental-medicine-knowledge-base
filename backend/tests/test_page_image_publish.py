from pathlib import Path
from typing import BinaryIO

import pytest
from PIL import Image

from app.services.document_processing import publish_page_image


def test_failed_render_preserves_previous_preview(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "000001.webp"
    original = Image.new("RGB", (12, 8), "white")
    publish_page_image(original, path)
    previous = path.read_bytes()

    def interrupted_save(
        self: Image.Image, output: BinaryIO, **_options: object
    ) -> None:
        output.write(b"partial")
        assert path.read_bytes() == previous
        raise OSError("simulated interruption")

    monkeypatch.setattr(Image.Image, "save", interrupted_save)
    with pytest.raises(OSError, match="simulated interruption"):
        publish_page_image(original, path)
    assert path.read_bytes() == previous
    assert list(tmp_path.iterdir()) == [path]
