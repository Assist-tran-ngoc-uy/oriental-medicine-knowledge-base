from pathlib import Path

from PIL import Image, UnidentifiedImageError

ALLOWED_IMAGE_FORMATS = {"JPEG": "image/jpeg", "PNG": "image/png", "TIFF": "image/tiff"}


def detect_and_validate_file(path: Path, max_pixels: int = 120_000_000) -> str:
    with path.open("rb") as handle:
        header = handle.read(8)
    if header.startswith(b"%PDF-"):
        with path.open("rb") as handle:
            handle.seek(max(0, path.stat().st_size - 4096))
            trailer = handle.read(4096)
        if b"%%EOF" not in trailer:
            raise ValueError("PDF không hoàn chỉnh hoặc bị hỏng")
        return "application/pdf"
    try:
        Image.MAX_IMAGE_PIXELS = max_pixels
        with Image.open(path) as image:
            image.verify()
            mime = ALLOWED_IMAGE_FORMATS.get(image.format or "")
            if mime is None:
                raise ValueError("Định dạng ảnh không được hỗ trợ")
            return mime
    except (UnidentifiedImageError, Image.DecompressionBombError) as exc:
        raise ValueError(
            "Tệp không phải PDF/ảnh hợp lệ hoặc có nguy cơ decompression bomb"
        ) from exc


def suffix_for_content_type(content_type: str) -> str:
    return {
        "application/pdf": ".pdf",
        "image/jpeg": ".jpg",
        "image/png": ".png",
        "image/tiff": ".tiff",
    }.get(content_type, ".bin")
