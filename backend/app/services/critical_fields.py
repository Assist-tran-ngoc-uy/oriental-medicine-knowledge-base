import re
from dataclasses import dataclass

from app.services.ocr_comparison import OCRComparisonService


@dataclass(frozen=True)
class CriticalField:
    field_type: str
    value: str
    start: int
    end: int
    reason: str


PATTERNS = {
    "DOSAGE": re.compile(
        r"(?<!\w)\d+(?:[.,]\d+)?(?:\s*[–-]\s*\d+(?:[.,]\d+)?)?\s*(?:mg|g|kg|ml|l|mcg|µg|chỉ|lạng|phân|viên|thang)\b",
        re.I,
    ),
    "NEGATION": re.compile(r"\b(?:không|chẳng|chớ|cấm|tránh|kiêng|chống chỉ định)\b", re.I),
    "ARTICLE_NUMBER": re.compile(r"(?:điều|thiên|mục)\s+(?:thứ\s+)?\d+", re.I),
    "ACUPOINT": re.compile(r"\bhuyệt\s+[A-ZÀ-Ỹa-zà-ỹ]{2,}(?:\s+[A-ZÀ-Ỹa-zà-ỹ]{2,}){0,3}", re.I),
}


class CriticalFieldValidationService:
    def extract(self, text: str, terminology: dict[str, str] | None = None) -> list[CriticalField]:
        fields: list[CriticalField] = []
        for field_type, pattern in PATTERNS.items():
            for match in pattern.finditer(text):
                fields.append(
                    CriticalField(
                        field_type,
                        match.group(),
                        match.start(),
                        match.end(),
                        "Luôn cần xác minh với ảnh gốc",
                    )
                )
        for term, term_type in (terminology or {}).items():
            for match in re.finditer(re.escape(term), text, re.IGNORECASE):
                if term_type in {"HERB", "FORMULA", "ACUPOINT"}:
                    fields.append(
                        CriticalField(
                            term_type,
                            match.group(),
                            match.start(),
                            match.end(),
                            "Thuật ngữ y học quan trọng",
                        )
                    )
        return sorted(fields, key=lambda item: (item.start, item.end))

    def compare_candidates(self, left: str, right: str) -> list[CriticalField]:
        comparison = OCRComparisonService().compare(left, right)
        warnings: list[CriticalField] = []
        if comparison.numeric_disagreement:
            warnings.append(
                CriticalField(
                    "NUMERIC_DISAGREEMENT",
                    "",
                    0,
                    max(len(left), len(right)),
                    "Hai candidate khác số, dấu thập phân hoặc khoảng số",
                )
            )
        if comparison.unit_disagreement:
            warnings.append(
                CriticalField(
                    "UNIT_DISAGREEMENT",
                    "",
                    0,
                    max(len(left), len(right)),
                    "Hai candidate khác đơn vị đo",
                )
            )
        left_neg = [
            item.value.casefold() for item in self.extract(left) if item.field_type == "NEGATION"
        ]
        right_neg = [
            item.value.casefold() for item in self.extract(right) if item.field_type == "NEGATION"
        ]
        if left_neg != right_neg:
            warnings.append(
                CriticalField(
                    "NEGATION_DISAGREEMENT",
                    "",
                    0,
                    max(len(left), len(right)),
                    "Candidate bị mất hoặc thêm từ phủ định",
                )
            )
        return warnings
