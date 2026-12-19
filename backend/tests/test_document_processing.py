from app.services.document_processing import unicode_text_quality


def test_unicode_quality_accepts_vietnamese_and_hanzi() -> None:
    assert unicode_text_quality("Thận khí thịnh. 腎氣盛。") > 0.9


def test_unicode_quality_rejects_replacement_characters() -> None:
    assert unicode_text_quality("\ufffd\ufffd\ufffd") == 0.0
