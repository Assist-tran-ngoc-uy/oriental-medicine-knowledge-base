import pytest

cv2 = pytest.importorskip("cv2")
np = pytest.importorskip("numpy")

from app.services.text_coverage import TextCoverageValidationService  # noqa: E402


@pytest.mark.model
def test_missing_small_annotation_and_second_column_are_flagged(tmp_path) -> None:
    image = np.full((500, 700), 255, dtype=np.uint8)
    cv2.putText(image, "COLUMN ONE", (30, 100), cv2.FONT_HERSHEY_SIMPLEX, 1, 0, 2)
    cv2.putText(image, "COLUMN TWO", (390, 100), cv2.FONT_HERSHEY_SIMPLEX, 1, 0, 2)
    cv2.putText(image, "small note", (390, 450), cv2.FONT_HERSHEY_SIMPLEX, 0.35, 0, 1)
    path = tmp_path / "columns.png"
    cv2.imwrite(str(path), image)
    first_column_only = [[[20, 65], [300, 65], [300, 115], [20, 115]]]
    issues = TextCoverageValidationService().analyze(path, first_column_only)
    assert any(
        item.issue_type in {"INK_REGION_WITHOUT_OCR", "SMALL_TEXT_MISSING"} for item in issues
    )
