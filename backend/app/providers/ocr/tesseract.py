import importlib.metadata
from pathlib import Path

from PIL import Image

from app.providers.ocr.base import OCRProvider, OCRResultLine

PROFILE_LANG = {
    "vietnamese": "vie",
    "chinese_simplified": "chi_sim",
    "chinese_traditional": "chi_tra",
    "mixed_vi_zh": "vie+chi_sim",
    "automatic": "vie+chi_sim",
}


class TesseractOCRProvider(OCRProvider):
    def recognize(self, image_path: Path, profile: str) -> list[OCRResultLine]:
        import pytesseract
        from pytesseract import Output

        language = PROFILE_LANG.get(profile, "vie+chi_sim")
        with Image.open(image_path) as image:
            data = pytesseract.image_to_data(
                image, lang=language, config="--oem 1 --psm 6", output_type=Output.DICT
            )
        version = str(pytesseract.get_tesseract_version())
        package_version = importlib.metadata.version("pytesseract")
        lines: list[OCRResultLine] = []
        for index, text in enumerate(data["text"]):
            text = str(text).strip()
            confidence = float(data["conf"][index])
            if not text or confidence < 0:
                continue
            x, y = int(data["left"][index]), int(data["top"][index])
            width, height = int(data["width"][index]), int(data["height"][index])
            lines.append(
                OCRResultLine(
                    text=text,
                    confidence=confidence / 100,
                    polygon=[[x, y], [x + width, y], [x + width, y + height], [x, y + height]],
                    language="zh" if language.startswith("chi") else "vi",
                    model_name=f"Tesseract:{language}",
                    model_version=f"{version};pytesseract={package_version}",
                )
            )
        return lines
