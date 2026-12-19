import pytest

from app.models.entities import ReviewStatus
from app.services.benchmark import calculate_ocr_metrics
from app.services.critical_fields import CriticalFieldValidationService
from app.services.ocr_comparison import OCRComparisonService
from app.services.verification_workflow import InvalidReviewTransition, validate_transition


def test_high_confidence_is_not_ground_truth() -> None:
    # Confidence is deliberately absent from comparison: even a 0.999 candidate remains wrong.
    result = OCRComparisonService().compare("Hoàng kỷ", "Hoàng kỳ", right_is_ground_truth=True)
    assert result.character_error_rate and result.character_error_rate > 0
    assert result.operations[0].left_text == "ỷ"
    assert result.operations[0].right_text == "ỳ"


def test_missing_whole_line_is_detected() -> None:
    result = OCRComparisonService().compare("Dòng một", "Dòng một\nDòng hai")
    assert result.missing_characters > 0 or result.inserted_characters > 0
    assert any(item.operation == "insert" for item in result.operations)


@pytest.mark.parametrize(
    ("left", "right", "warning"),
    [
        ("Dùng 15 g", "Dùng 1,5 g", "NUMERIC_DISAGREEMENT"),
        ("Dùng 10 mg", "Dùng 10 g", "UNIT_DISAGREEMENT"),
        ("Dùng khi có thai", "Không dùng khi có thai", "NEGATION_DISAGREEMENT"),
    ],
)
def test_critical_medical_disagreements(left: str, right: str, warning: str) -> None:
    issues = CriticalFieldValidationService().compare_candidates(left, right)
    assert warning in {item.field_type for item in issues}


def test_two_models_can_agree_and_still_both_be_wrong() -> None:
    metrics_a = calculate_ocr_metrics("0,5 g Hoàng kỷ", "0,5 g Hoàng kỳ")
    metrics_b = calculate_ocr_metrics("0,5 g Hoàng kỷ", "0,5 g Hoàng kỳ")
    assert metrics_a.character_error_rate == metrics_b.character_error_rate
    assert metrics_a.character_error_rate > 0


def test_two_models_disagree_without_claiming_accuracy() -> None:
    result = OCRComparisonService().compare("Hoàng kỳ", "Hoàng kỷ")
    assert result.character_error_rate is None
    assert result.agreement_rate < 1


def test_unreadable_character_cannot_be_verified_directly() -> None:
    with pytest.raises(InvalidReviewTransition):
        validate_transition(ReviewStatus.RAW, ReviewStatus.VERIFIED)
    validate_transition(ReviewStatus.VALIDATING, ReviewStatus.UNCERTAIN)


def test_vietnamese_diacritic_and_han_are_compared_verbatim() -> None:
    result = OCRComparisonService().compare("腎 khí", "肾 khi")
    assert result.chinese_character_disagreement
    assert result.diacritic_disagreement is False
    assert result.left_normalized.startswith("腎")


def test_decimal_and_numeric_accuracy_are_separate() -> None:
    metrics = calculate_ocr_metrics("Liều 15 g", "Liều 1,5 g")
    assert metrics.numeric_accuracy == 0
    assert metrics.character_error_rate > 0
