from app.providers.ocr.base import OCRResultLine
from app.services.ocr_validation import validate_ocr_line


def line(text: str, confidence: float = 0.99) -> OCRResultLine:
    return OCRResultLine(text, confidence, [[0, 0], [10, 0], [10, 10], [0, 10]], "vi", "mock", "1")


def test_low_confidence_critical_medical_field_is_flagged() -> None:
    issues = validate_ocr_line(line("Dùng 0.5 g, không dùng khi có thai", 0.8), 0.85, [])
    types = {issue.issue_type for issue in issues}
    assert "LOW_CONFIDENCE" in types
    assert "MEDICAL_CRITICAL_FIELD" in types


def test_terminology_is_suggestion_only() -> None:
    original = line("Hoàng kỷ")
    issues = validate_ocr_line(original, 0.85, ["Hoàng kỳ"])
    assert original.text == "Hoàng kỷ"
    assert any(issue.suggestion == "Hoàng kỳ" for issue in issues)
