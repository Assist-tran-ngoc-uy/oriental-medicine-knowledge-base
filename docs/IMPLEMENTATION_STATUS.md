# Trạng thái triển khai

Ngày cập nhật: 2026-12-18.

## Đã triển khai

- Modular monolith, Compose core/ocr/embedding, schema/migration, auth, book CRUD/upload/checksum.
- PDFium render từng trang, text quality, resumable job model, OCR PP-OCRv5 + Tesseract multi-pass.
- Attempt/candidate/difference/coverage/critical-field persistence và review state machine hai lượt.
- Review UI 3 cột, bbox, zoom, keyboard page navigation, optimistic locking và QA overlay.
- Chunk strategies cơ bản, provenance, outbox/stale invalidation, BGE-M3 dense+sparse, Qdrant RRF.
- Ground Truth dataset locking/export, benchmark primitives và dashboard không tạo metric giả.
- Unit/regression tests cho comparison, critical values, chunk crossing pages, gate/stale/rebuild.
- RBAC bốn role, API/UI quản lý user, JWT access/refresh rotation/revoke và migration 0003.

## Bổ sung ngày 2026-12-18

- **Import/export thuật ngữ** (`app/services/terminology_io.py`):
  - `GET /terminology/export?format=json|csv`: CSV có BOM UTF-8, alias nối bằng `|`, ô bắt đầu bằng `= + - @` được thêm `'` để chống CSV formula injection.
  - `POST /terminology/import?dry_run=` nhận multipart `.csv`/`.json`, giới hạn `MAX_TERMINOLOGY_IMPORT_MB` (mặc định 5).
  - Mục import **không bao giờ** được tự đặt `verified=true`. Mục đã xác minh không bị ghi đè; khác biệt được báo lỗi để người có chuyên môn sửa tay.
  - Import là nguyên tử: có bất kỳ lỗi nào (trùng khóa trong tệp, sai schema, xung đột với mục đã xác minh) thì trả `422` kèm danh sách lỗi và không ghi gì.
- **Benchmark runner** (`app/services/benchmark_runner.py`):
  - `POST /ground-truth/datasets/{id}/benchmark-runs` chỉ chạy trên bộ đã `LOCKED`, mặc định split `EVALUATION`.
  - Chấm OCR thô đã lưu (`normalized_text` của dòng current), không dùng `corrected_text` và không chạy model.
  - Lưu metric từng mẫu (CER, WER, numeric, terminology) kèm dimension: page, book_type, ngôn ngữ, model, `contains_han`, `ocr_available`. Lưu thêm giá trị trung bình theo `all`, `book_type`, `contains_han`, `ocr_available`.
  - Trang chưa có OCR được chấm với prediction rỗng (CER = 1.0), không bị loại khỏi trung bình.
  - Metric không áp dụng (ví dụ Ground Truth không có số) lưu `null`, không gán 0 hoặc 1.
  - `GET /ground-truth/datasets/{id}/benchmark-runs`, `GET /benchmark-runs/{id}`.
  - `/quality/metrics` nay trả trung bình của run COMPLETED gần nhất kèm model và split. Trước đây endpoint này lấy trung bình trộn mọi run và mọi model.
- **Scripts**:
  - `backend/scripts/download_ocr_models.py`: tải PP-OCRv5 mobile cho các ngôn ngữ trong `PROFILE_LANGS` và kiểm gói Tesseract.
  - `backend/scripts/download_embedding_model.py`: tải `EMBEDDING_MODEL` qua `huggingface_hub`.
  - `backend/scripts/run_benchmark.py`: chạy benchmark từ CLI.
  - `scripts/backup.ps1`: pg_dump `-Fc`, copy storage originals/pages/crops, snapshot Qdrant, `manifest.json` SHA256, tạm dừng worker đang chạy rồi bật lại.
  - `scripts/restore.ps1`: kiểm checksum, yêu cầu gõ `RESTORE` (hoặc `-Force`), pg_restore, storage, upload snapshot Qdrant. Nếu không có snapshot, cảnh báo cần reindex.
- Test mới: `tests/test_terminology_io.py`, `tests/test_benchmark_runner.py`, thêm case trong `tests/test_api.py`.

## Auth/RBAC hoàn tất ngày 2026-12-18

- Quyền ghi được chốt theo role; reviewer phải là hai tài khoản khác nhau để chuyển sang `VERIFIED`.
- API `/users`, `/auth/me`, `/auth/refresh`, `/auth/logout`; frontend tự refresh một lần và có màn hình quản lý user cho admin.
- Token version thu hồi toàn bộ phiên khi logout/refresh rotation/đổi role, mật khẩu hoặc khóa tài khoản.
- Chi tiết và ma trận quyền: [TODO_AUTH_RBAC.md](TODO_AUTH_RBAC.md).

## Chưa hoàn thành đầy đủ

- Layout model nhiều cột/chữ dọc, dewarping và parser cấu trúc có UI chỉnh sửa hoàn chỉnh.
- Merge/split/add OCR line, drag bbox, autosave debounce và assignment UI chuyên biệt.
- Parent-child chunk đầy đủ cho mọi loại sách; lightweight embedding adapter dense-only.
- Dashboard biểu đồ chi tiết cho benchmark; UI import/export thuật ngữ; bộ Ground Truth thực 20 trang.
- Reconciliation outbox consumer, kiểm thử trực tiếp trình duyệt, OCR lại theo vùng và searchable PDF.
- `backup.ps1`/`restore.ps1` mới chỉ được kiểm cú pháp, chưa chạy thử trên stack Docker thật.

## Kết quả kiểm tra thật (2026-12-18, image `--target test`)

Kiểm thử API live sau migration 0005 đã chạy PDF ảnh Việt–Hán qua PP-OCRv5 CPU, PostgreSQL, QA, chunking và export TXT/JSON UTF-8. Ảnh preview và các dòng OCR còn truy cập được sau restart. Xem [bàn giao](../HANDOFF.md) và [tiến độ](../PROGRESS.md) để biết phạm vi kiểm thử và việc còn mở.

- `pytest -m "not model and not integration"`: **36 passed**, 1 skipped, 1 deselected.
- `ruff check app tests scripts`: **All checks passed**.
- `ruff format --check app tests scripts`: **68 files already formatted**.
- `mypy app`: **Success: no issues found in 53 source files**.
- Frontend production Docker build: **thành công** (TypeScript + Vite).
- Alembic 0001 → 0003 chạy thành công trên DB mới; 0003 cũng thêm `token_version` thành công trên schema cũ.

Không tuyên bố Phase 1 hoàn thành. Cần chạy test/build trong môi trường đích và hoàn tất quality-gate E2E trước dữ liệu production.
