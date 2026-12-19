import gc
import importlib.metadata
import re
from pathlib import Path
from typing import Any

from app.providers.ocr.base import OCRProvider, OCRResultLine

HAN_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
PROFILE_LANGS = {
    "vietnamese": ["vi"],
    "chinese_simplified": ["ch"],
    "chinese_traditional": ["chinese_cht"],
    "mixed_vi_zh": ["ch", "vi"],
    "automatic": ["ch", "vi"],
}


class PaddleOCRProvider(OCRProvider):
    """Lazy local PP-OCRv5 adapter. One language model is resident at a time."""

    def recognize(self, image_path: Path, profile: str) -> list[OCRResultLine]:
        languages = PROFILE_LANGS.get(profile)
        if languages is None:
            raise ValueError(f"OCR profile không hợp lệ: {profile}")
        candidates: list[OCRResultLine] = []
        for language in languages:
            candidates.extend(self._run_once(image_path, language))
            gc.collect()
        return self._merge_multilingual(candidates)

    def _run_once(self, image_path: Path, language: str) -> list[OCRResultLine]:
        from paddleocr import PaddleOCR

        pipeline = PaddleOCR(
            lang=language,
            ocr_version="PP-OCRv5",
            text_detection_model_name="PP-OCRv5_mobile_det",
            text_recognition_model_name="PP-OCRv5_mobile_rec",
            use_doc_orientation_classify=False,
            use_doc_unwarping=False,
            use_textline_orientation=False,
            device="cpu",
        )
        version = importlib.metadata.version("paddleocr")
        lines: list[OCRResultLine] = []
        for result in pipeline.predict(str(image_path)):
            data: dict[str, Any] = result.json
            payload = data.get("res", data)
            texts = payload.get("rec_texts", [])
            scores = payload.get("rec_scores", [])
            polygons = payload.get("rec_polys", [])
            for text, score, polygon in zip(texts, scores, polygons, strict=True):
                if str(text).strip():
                    lines.append(
                        OCRResultLine(
                            text=str(text),
                            confidence=float(score),
                            polygon=[[float(x), float(y)] for x, y in polygon],
                            language="zh" if language.startswith("ch") else "vi",
                            model_name=f"PP-OCRv5_mobile_det+PP-OCRv5_mobile_rec:{language}",
                            model_version=version,
                        )
                    )
        del pipeline
        return lines

    def _merge_multilingual(self, candidates: list[OCRResultLine]) -> list[OCRResultLine]:
        chosen: list[OCRResultLine] = []
        for candidate in sorted(candidates, key=lambda item: (self._top(item), self._left(item))):
            overlap_index = next(
                (index for index, item in enumerate(chosen) if self._iou(candidate, item) >= 0.6),
                None,
            )
            if overlap_index is None:
                chosen.append(candidate)
                continue
            current = chosen[overlap_index]
            candidate_script_match = bool(HAN_RE.search(candidate.text)) == (
                candidate.language == "zh"
            )
            current_script_match = bool(HAN_RE.search(current.text)) == (current.language == "zh")
            if (candidate_script_match, candidate.confidence) > (
                current_script_match,
                current.confidence,
            ):
                chosen[overlap_index] = candidate
        return sorted(chosen, key=lambda item: (self._top(item), self._left(item)))

    @staticmethod
    def _bounds(line: OCRResultLine) -> tuple[float, float, float, float]:
        xs = [point[0] for point in line.polygon]
        ys = [point[1] for point in line.polygon]
        return min(xs), min(ys), max(xs), max(ys)

    def _iou(self, left: OCRResultLine, right: OCRResultLine) -> float:
        ax1, ay1, ax2, ay2 = self._bounds(left)
        bx1, by1, bx2, by2 = self._bounds(right)
        intersection = max(0.0, min(ax2, bx2) - max(ax1, bx1)) * max(
            0.0, min(ay2, by2) - max(ay1, by1)
        )
        union = (ax2 - ax1) * (ay2 - ay1) + (bx2 - bx1) * (by2 - by1) - intersection
        return intersection / union if union else 0.0

    def _top(self, line: OCRResultLine) -> float:
        return self._bounds(line)[1]

    def _left(self, line: OCRResultLine) -> float:
        return self._bounds(line)[0]
