# Cơ sở dữ liệu

Tất cả entity dùng UUID và timestamp timezone. `books` tách `book_editions` để phân biệt ấn bản. `book_files.sha256` phát hiện tệp trùng. `document_pages` lưu transform PDF point → pixel. `ocr_lines` có generation/is_current; raw text không bị ghi đè. `ocr_revisions` và `ocr_verifications` giữ lịch sử người sửa/duyệt.

QA dùng `ocr_processing_attempts`, `ocr_candidates`, `ocr_candidate_differences`, `ocr_coverage_issues`, `ocr_critical_fields`, assignments/verifications. Ground Truth và benchmark tách khỏi production content. Chunk provenance dùng `chunk_sources` với offset và polygon. `vector_index_records.status` có `INDEXED`, `STALE`, `BLOCKED`.

Không lưu ảnh/base64 trong DB. Các list/polygon/config dùng JSON; trường lọc thường xuyên có index. Migration nằm tại `backend/migrations`.

