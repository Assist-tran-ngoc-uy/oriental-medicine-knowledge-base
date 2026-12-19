import re
import unicodedata
from dataclasses import dataclass

from rapidfuzz import fuzz, process

from app.providers.ocr.base import OCRResultLine


@dataclass(frozen=True)
class ValidationIssue:
    issue_type: str
    severity: str
    message: str
    suggestion: str | None = None


CRITICAL_MEDICAL_RE = re.compile(
    r"\b(?:mg|g|ml|l|thang|viên|lạng|chỉ|phân|kiêng|cấm|không|chống chỉ định)\b",
    re.IGNORECASE,
)
ODD_REPEAT_RE = re.compile(r"(.)\1{4,}")
SUSPICIOUS_DOSE_RE = re.compile(r"\b\d+[.,]\d+[.,]\d+\s*(?:mg|g|ml)\b", re.IGNORECASE)


def validate_ocr_line(
    line: OCRResultLine, low_threshold: float, terminology: list[str]
) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    if line.confidence < low_threshold:
        issues.append(ValidationIssue("LOW_CONFIDENCE", "HIGH", "Độ tin cậy OCR thấp"))
    if "\ufffd" in line.text or any(unicodedata.category(char) == "Cc" for char in line.text):
        issues.append(ValidationIssue("INVALID_UNICODE", "HIGH", "Có ký tự Unicode bất thường"))
    if ODD_REPEAT_RE.search(line.text):
        issues.append(ValidationIssue("REPEATED_CHARACTER", "MEDIUM", "Ký tự lặp bất thường"))
    if SUSPICIOUS_DOSE_RE.search(line.text):
        issues.append(
            ValidationIssue("SUSPICIOUS_DOSE", "CRITICAL", "Liều lượng có nhiều dấu thập phân")
        )
    if CRITICAL_MEDICAL_RE.search(line.text) and line.confidence < 0.98:
        issues.append(
            ValidationIssue(
                "MEDICAL_CRITICAL_FIELD",
                "CRITICAL",
                "Trường y học quan trọng cần kiểm tra thủ công",
            )
        )
    for word in re.findall(r"[A-Za-zÀ-ỹ]{4,}", line.text):
        match = process.extractOne(word, terminology, scorer=fuzz.WRatio, score_cutoff=82)
        if match and match[0].casefold() != word.casefold():
            issues.append(
                ValidationIssue(
                    "TERMINOLOGY_NEAR_MATCH", "MEDIUM", f"Thuật ngữ nghi ngờ: {word}", str(match[0])
                )
            )
    return issues
