"""Generate an image-only PDF and prove that the local PP-OCRv5 model reads it."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.providers.ocr.paddle import PaddleOCRProvider  # noqa: E402

OUTPUT_DIR = Path("/data/storage/fixtures")
FONT_CANDIDATES = (
    Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
)


def _font(size: int) -> ImageFont.FreeTypeFont:
    path = next((candidate for candidate in FONT_CANDIDATES if candidate.exists()), None)
    if path is None:
        raise RuntimeError("Không tìm thấy font kiểm thử Việt/Hán trong OCR image")
    return ImageFont.truetype(str(path), size=size)


def main() -> int:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    image_path = OUTPUT_DIR / "real-ocr-vi-han.png"
    pdf_path = OUTPUT_DIR / "real-ocr-vi-han-image-only.pdf"
    result_path = OUTPUT_DIR / "real-ocr-result.json"

    image = Image.new("RGB", (1800, 1100), "white")
    draw = ImageDraw.Draw(image)
    title_font = _font(72)
    body_font = _font(58)
    draw.text((110, 100), "Y HỌC CỔ TRUYỀN", font=title_font, fill="black")
    draw.text((110, 280), "Không dùng quá 2.5 g mỗi ngày.", font=body_font, fill="black")
    draw.text((110, 440), "黃帝內經  傷寒論", font=body_font, fill="black")
    draw.text((110, 600), "Bài thuốc số 12 — uống 2 lần.", font=body_font, fill="black")
    image.save(image_path, dpi=(240, 240))
    image.save(pdf_path, "PDF", resolution=240.0)

    lines = PaddleOCRProvider().recognize(image_path, "automatic")
    payload = {
        "engine": "PP-OCRv5 local CPU",
        "fixture_image": str(image_path),
        "fixture_pdf": str(pdf_path),
        "line_count": len(lines),
        "lines": [
            {
                "text": line.text,
                "confidence": line.confidence,
                "polygon": line.polygon,
                "language": line.language,
                "model_name": line.model_name,
                "model_version": line.model_version,
            }
            for line in lines
        ],
    }
    result_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    if not lines:
        raise RuntimeError("PP-OCRv5 đã chạy nhưng không trả về dòng chữ nào")
    if any(len(line.polygon) < 4 for line in lines):
        raise RuntimeError("PP-OCRv5 trả bounding box không hợp lệ")
    print(json.dumps(payload, ensure_ascii=False, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
