import re
from dataclasses import dataclass

from app.services.ocr_comparison import OCRComparisonService


@dataclass(frozen=True)
class OCRBenchmarkMetrics:
    character_error_rate: float
    word_error_rate: float
    numeric_accuracy: float | None
    terminology_accuracy: float | None


def calculate_ocr_metrics(
    prediction: str, ground_truth: str, terminology: list[str] | None = None
) -> OCRBenchmarkMetrics:
    comparison = OCRComparisonService().compare(
        prediction, ground_truth, right_is_ground_truth=True
    )
    number_pattern = re.compile(r"(?<!\w)\d+(?:[.,]\d+)?")
    predicted_numbers = number_pattern.findall(prediction)
    truth_numbers = number_pattern.findall(ground_truth)
    numeric_accuracy = None
    if truth_numbers:
        matches = sum(
            left == right for left, right in zip(predicted_numbers, truth_numbers, strict=False)
        )
        numeric_accuracy = matches / len(truth_numbers)
    terminology_accuracy = None
    relevant_terms = [
        term for term in (terminology or []) if term.casefold() in ground_truth.casefold()
    ]
    if relevant_terms:
        terminology_accuracy = sum(
            term.casefold() in prediction.casefold() for term in relevant_terms
        ) / len(relevant_terms)
    return OCRBenchmarkMetrics(
        character_error_rate=comparison.character_error_rate or 0.0,
        word_error_rate=comparison.word_error_rate or 0.0,
        numeric_accuracy=numeric_accuracy,
        terminology_accuracy=terminology_accuracy,
    )
