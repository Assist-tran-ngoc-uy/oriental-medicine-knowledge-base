from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class CoverageIssue:
    issue_type: str
    severity: str
    polygon: list[list[float]]
    evidence: dict[str, float | int | str]


class TextCoverageValidationService:
    """Independent ink/connected-component coverage check; results remain review suggestions."""

    def analyze(
        self, image_path: Path, ocr_polygons: list[list[list[float]]]
    ) -> list[CoverageIssue]:
        import cv2

        image = cv2.imread(str(image_path), cv2.IMREAD_GRAYSCALE)
        if image is None:
            raise ValueError("Không đọc được ảnh để kiểm tra coverage")
        height, width = image.shape
        binary = cv2.adaptiveThreshold(
            image, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 31, 15
        )
        kernel = cv2.getStructuringElement(
            cv2.MORPH_RECT, (max(3, width // 250), max(2, height // 1000))
        )
        grouped = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel)
        count, _, stats, _ = cv2.connectedComponentsWithStats(grouped, 8)
        issues: list[CoverageIssue] = []
        boxes = [self._bounds(polygon) for polygon in ocr_polygons if polygon]
        minimum_area = max(20, width * height // 2_000_000)
        for index in range(1, count):
            x, y, w, h, area = [int(value) for value in stats[index]]
            aspect = w / max(h, 1)
            if area < minimum_area or w < 2 or h < 2 or aspect > 80 or aspect < 0.03:
                continue
            component = (x, y, x + w, y + h)
            covered = max((self._intersection_ratio(component, box) for box in boxes), default=0.0)
            if covered < 0.35:
                issue_type = "SMALL_TEXT_MISSING" if h < height * 0.02 else "INK_REGION_WITHOUT_OCR"
                issues.append(
                    CoverageIssue(
                        issue_type,
                        "HIGH" if area > minimum_area * 5 else "MEDIUM",
                        [[x, y], [x + w, y], [x + w, y + h], [x, y + h]],
                        {"ink_area": area, "ocr_coverage": covered, "aspect_ratio": aspect},
                    )
                )
        for polygon in ocr_polygons:
            x1, y1, x2, y2 = self._bounds(polygon)
            if x1 <= 2 or y1 <= 2 or x2 >= width - 2 or y2 >= height - 2:
                issues.append(
                    CoverageIssue(
                        "LINE_TOUCHES_PAGE_EDGE",
                        "MEDIUM",
                        polygon,
                        {"image_width": width, "image_height": height},
                    )
                )
        return issues

    @staticmethod
    def _bounds(polygon: list[list[float]]) -> tuple[float, float, float, float]:
        xs, ys = [point[0] for point in polygon], [point[1] for point in polygon]
        return min(xs), min(ys), max(xs), max(ys)

    @staticmethod
    def _intersection_ratio(
        left: tuple[float, float, float, float], right: tuple[float, float, float, float]
    ) -> float:
        x1, y1, x2, y2 = left
        a1, b1, a2, b2 = right
        intersection = max(0.0, min(x2, a2) - max(x1, a1)) * max(0.0, min(y2, b2) - max(y1, b1))
        area = max(1.0, (x2 - x1) * (y2 - y1))
        return intersection / area
