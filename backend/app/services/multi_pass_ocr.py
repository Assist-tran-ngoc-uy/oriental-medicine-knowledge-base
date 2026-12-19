import time
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageEnhance, ImageFilter, ImageOps

from app.providers.ocr.base import OCRProvider, OCRResultLine


@dataclass(frozen=True)
class OCRAttemptResult:
    attempt_number: int
    provider: str
    preprocessing_config: dict[str, object]
    region_polygon: list[list[float]] | None
    image_reference: str
    processing_time_ms: int
    lines: list[OCRResultLine]


class MultiPassOCRService:
    def __init__(
        self,
        primary: OCRProvider,
        fallback: OCRProvider | None,
        crop_root: Path,
        max_attempts_per_region: int = 3,
        retry_threshold: float = 0.95,
        crop_padding: int = 12,
    ) -> None:
        self.primary = primary
        self.fallback = fallback
        self.crop_root = crop_root
        self.max_attempts = max_attempts_per_region
        self.retry_threshold = retry_threshold
        self.crop_padding = crop_padding

    def process(self, image_path: Path, profile: str, page_key: str) -> list[OCRAttemptResult]:
        self.crop_root.mkdir(parents=True, exist_ok=True)
        started = time.perf_counter()
        initial = self.primary.recognize(image_path, profile)
        attempts = [
            OCRAttemptResult(
                attempt_number=1,
                provider=type(self.primary).__name__,
                preprocessing_config={"source": "original_or_deskewed"},
                region_polygon=None,
                image_reference=str(image_path),
                processing_time_ms=int((time.perf_counter() - started) * 1000),
                lines=initial,
            )
        ]
        for index, line in enumerate(initial):
            if line.confidence >= self.retry_threshold or self.max_attempts < 2:
                continue
            crop_path, offset, region = self._crop(image_path, line.polygon, page_key, index)
            prepared = self._prepare(crop_path, page_key, index)
            started = time.perf_counter()
            retry_lines = self._offset(self.primary.recognize(prepared, profile), offset)
            attempts.append(
                OCRAttemptResult(
                    2,
                    type(self.primary).__name__,
                    {
                        "grayscale": True,
                        "clahe_equivalent": True,
                        "adaptive_threshold": True,
                        "crop_padding": self.crop_padding,
                    },
                    region,
                    str(prepared),
                    int((time.perf_counter() - started) * 1000),
                    retry_lines,
                )
            )
            if self.fallback is not None and self.max_attempts >= 3:
                started = time.perf_counter()
                fallback_lines = self._offset(self.fallback.recognize(prepared, profile), offset)
                attempts.append(
                    OCRAttemptResult(
                        3,
                        type(self.fallback).__name__,
                        {"source": "pass_2_preprocessed_crop", "crop_padding": self.crop_padding},
                        region,
                        str(prepared),
                        int((time.perf_counter() - started) * 1000),
                        fallback_lines,
                    )
                )
        return attempts

    def select_best_lines(self, attempts: list[OCRAttemptResult]) -> list[OCRResultLine]:
        """Select observed candidates only; never synthesize missing characters."""
        if not attempts:
            return []
        selected = list(attempts[0].lines)
        for attempt in attempts[1:]:
            for candidate in attempt.lines:
                overlap = [
                    (index, self._iou(candidate.polygon, current.polygon))
                    for index, current in enumerate(selected)
                ]
                best = max(overlap, key=lambda item: item[1], default=(-1, 0.0))
                if best[1] >= 0.5:
                    current = selected[best[0]]
                    if candidate.confidence > current.confidence:
                        selected[best[0]] = candidate
                elif candidate.confidence >= self.retry_threshold:
                    selected.append(candidate)
        return sorted(
            selected,
            key=lambda line: (
                min(point[1] for point in line.polygon),
                min(point[0] for point in line.polygon),
            ),
        )

    @staticmethod
    def _iou(left: list[list[float]], right: list[list[float]]) -> float:
        def bounds(polygon: list[list[float]]) -> tuple[float, float, float, float]:
            xs, ys = [point[0] for point in polygon], [point[1] for point in polygon]
            return min(xs), min(ys), max(xs), max(ys)

        ax1, ay1, ax2, ay2 = bounds(left)
        bx1, by1, bx2, by2 = bounds(right)
        intersection = max(0.0, min(ax2, bx2) - max(ax1, bx1)) * max(
            0.0, min(ay2, by2) - max(ay1, by1)
        )
        union = (ax2 - ax1) * (ay2 - ay1) + (bx2 - bx1) * (by2 - by1) - intersection
        return intersection / union if union else 0.0

    def _crop(
        self, image_path: Path, polygon: list[list[float]], page_key: str, index: int
    ) -> tuple[Path, tuple[int, int], list[list[float]]]:
        with Image.open(image_path) as image:
            xs, ys = [point[0] for point in polygon], [point[1] for point in polygon]
            left = max(0, int(min(xs)) - self.crop_padding)
            top = max(0, int(min(ys)) - self.crop_padding)
            right = min(image.width, int(max(xs)) + self.crop_padding)
            bottom = min(image.height, int(max(ys)) + self.crop_padding)
            crop = image.crop((left, top, right, bottom))
            path = self.crop_root / f"{page_key}-{index:04d}-raw.png"
            crop.save(path)
        region = [[left, top], [right, top], [right, bottom], [left, bottom]]
        return path, (left, top), region

    def _prepare(self, crop_path: Path, page_key: str, index: int) -> Path:
        with Image.open(crop_path) as image:
            gray = ImageOps.grayscale(image)
            enhanced = ImageEnhance.Contrast(gray).enhance(1.8).filter(ImageFilter.MedianFilter(3))
            threshold = enhanced.point(lambda pixel: 255 if pixel > 165 else 0)
            path = self.crop_root / f"{page_key}-{index:04d}-threshold.png"
            threshold.save(path)
        return path

    @staticmethod
    def _offset(lines: list[OCRResultLine], offset: tuple[int, int]) -> list[OCRResultLine]:
        x_offset, y_offset = offset
        return [
            OCRResultLine(
                line.text,
                line.confidence,
                [[x + x_offset, y + y_offset] for x, y in line.polygon],
                line.language,
                line.model_name,
                line.model_version,
            )
            for line in lines
        ]
