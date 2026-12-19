"""Tải model PP-OCRv5 vào cache của worker OCR. Chỉ chạy trong image/profile `ocr`."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.providers.ocr.paddle import PROFILE_LANGS  # noqa: E402


def main() -> int:
    from paddleocr import PaddleOCR

    languages = sorted({language for values in PROFILE_LANGS.values() for language in values})
    for language in languages:
        print(f"Tải PP-OCRv5 mobile cho lang={language} ...", flush=True)
        PaddleOCR(
            lang=language,
            ocr_version="PP-OCRv5",
            text_detection_model_name="PP-OCRv5_mobile_det",
            text_recognition_model_name="PP-OCRv5_mobile_rec",
            use_doc_orientation_classify=False,
            use_doc_unwarping=False,
            use_textline_orientation=False,
            device="cpu",
        )
    try:
        import pytesseract

        available = set(pytesseract.get_tesseract_languages())
        missing = {"vie", "chi_sim", "chi_tra"} - available
        if missing:
            print(f"CẢNH BÁO: Tesseract thiếu gói ngôn ngữ {sorted(missing)}", flush=True)
        else:
            print("Tesseract: vie, chi_sim, chi_tra sẵn sàng", flush=True)
    except Exception as exc:
        print(f"CẢNH BÁO: không kiểm tra được Tesseract ({type(exc).__name__})", flush=True)
    print("Hoàn tất tải model OCR.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
