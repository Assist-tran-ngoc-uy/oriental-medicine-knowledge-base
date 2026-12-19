# PROGRESS — OCR sách end-to-end

## 2026-12-18 — Đang thực hiện

- [x] Core stack đang chạy và health check đạt.
- [x] Tạo tài liệu bàn giao liên tục (`HANDOFF.md`, `PROGRESS.md`).
- [ ] Audit đầy đủ pipeline và chốt gap list.
- [ ] Hoàn thiện backend processing/OCR persistence.
- [x] Migration tách `ProcessingStatus` / `ReviewStatus` / `IndexStatus`, áp dụng PostgreSQL.
- [x] Auto-chain PROCESS → OCR → CHUNK → EMBED, xác nhận job EMBED đã được xếp trước review.
- [x] Review Queue có priority/filter/deep-link trong source.
- [ ] Incremental reindex và search policy ba mode.
- [ ] Pause/resume/retry và progress realtime/polling bền vững.
- [ ] Export TXT/Markdown/JSON/searchable PDF.
- [ ] Hoàn thiện frontend upload/process/OCR/review/export.
- [x] Build worker-ocr, tải PP-OCRv5 và chạy nhận dạng thật trên CPU.
- [ ] Chạy E2E frontend → backend → worker → PostgreSQL → export.
- [ ] Cập nhật tài liệu sử dụng và danh sách phần còn thiếu.

### Kiểm thử live trên sách mẫu

- Upload PDF ảnh 1 trang → OCR PP-OCRv5/Tesseract → QA → lưu → CHUNK → export TXT UTF-8 và JSON đã đạt. Ảnh trang 2250 × 1375, có 11 dòng/đoạn OCR, gồm 4 dòng PaddleOCR và các đoạn từ fallback. QA ghi nhận trường số cần kiểm duyệt.
- API trả lại ảnh và 11 dòng sau restart. Đã kiểm tọa độ trong phạm vi ảnh. Kiểm tra căn khung và thao tác review trực tiếp trên trình duyệt còn mở do mã lỗi Windows 1920.
- BGE-M3 load và encode câu Việt–Hán thật. Worker embedding và Qdrant đã khởi động. Job đầu tiên từ chối chunk sách cổ do IDs nội bộ của parser không khớp ID dòng OCR. Đã sửa parser giữ ID nguồn và offset đúng, có test regression. Job CHUNK sửa lại sách mẫu đang chờ worker-core. Chỉ tuyên bố ghi vector thành công sau khi kiểm tra cả Qdrant và PostgreSQL.
- Sách nhập thực tế `Hoàng đế nội kinh` (575 trang) đã lưu PDF. Kiểm tra lúc đang xử lý thấy PROCESS 323/575, 0 chunk và 0 vector. Còn một lệnh PROCESS trùng đang chờ. Không cần gửi thêm lệnh phân tích.
- Upload UI hỗ trợ tạo hồ sơ ngay từ tệp, hiển thị phần trăm byte và trạng thái máy chủ đang lưu. Màn hình Upload có bảng tiến trình sách đang chọn, ngăn bấm Phân tích khi thấy job PROCESS/OCR đang chờ hoặc đang chạy.
- Backend pytest nhanh với source mới: 39 passed, 1 skipped, 1 deselected.

### Khôi phục sách Hoàng đế nội kinh

- PDF thực tế gồm 575 trang. Job PROCESS đầu đã hoàn tất 575/575. Job PROCESS trùng chạy lại ngay sau đó và ghi trực tiếp vào cùng ảnh WebP, đồng thời OCR dừng ở trang 1 với lỗi OpenCV `!buf.empty()`.
- Đã tạm dừng đúng job PROCESS trùng. Kiểm tra storage có đủ 575 WebP, không thiếu/không có tệp rỗng, và Pillow giải mã được ảnh trang 1 (2175 × 2963).
- Đã gửi lại OCR từ ảnh đã lưu, job `ceba3945-3adf-453c-af70-26c85ef296e4`, giữ `auto_pipeline=true`. Theo dõi số trang OCR thật qua `current_item/total_items` và dòng OCR đã commit vào PostgreSQL.
- Sửa code render ghi file tạm cùng filesystem rồi thay thế nguyên tử. Endpoint dùng lại job đang hoạt động khi sách, loại và tham số giống nhau. Test hồi quy bao phủ lần ghi bị cắt giữa chừng và yêu cầu PROCESS lặp.
- OCR thô có nguồn hợp lệ được chia đoạn/lập chỉ mục trước kiểm duyệt. Vẫn lưu lỗi, bounding box, ứng viên và trạng thái để rà soát sau. Đối chiếu Qdrant bằng phép đếm point lọc theo `book_id`.
- Kiểm thử nhanh sau bản sửa: 41 passed, 1 skipped, 1 deselected. Ruff sạch.
- Xác minh Qdrant live sau khi sửa nguồn chunk: sách mẫu có point `2128b2d2-ea18-4584-9f6b-7f179fc04870` với `INDEXED`, `NEEDS_REVIEW` và `has_critical_issues=true`. Đây là sách mẫu, không phải sách 575 trang. Worker xử lý sách thật đang chạy OCR lần mới.

### Lập chỉ mục theo trang cho sách Hoàng đế nội kinh

- Đã bật worker `worker-page-index` cho job OCR thực đang chạy, không restart OCR. Job đánh dấu chế độ theo trang trong PostgreSQL; worker đọc các dòng đã commit mỗi 8 giây và gửi EMBED khi có chunk mới.
- Đã đối chiếu Qdrant của đúng sách thực: **6 point từ trang 1–4** trong khi OCR mới tới trang 5/575. Trang 5 có 3 chunk đang chờ ở thời điểm kiểm tra. Các point có `UNCERTAIN` hoặc `NEEDS_REVIEW`, không tự đổi nội dung OCR.
- Test hồi quy xác nhận trang có dòng OCR đã lưu được lập chunk dù trang tiếp theo còn xử lý, vẫn qua được gate khi `UNCERTAIN`, và lượt quét kế tiếp không tạo trùng.
- Đã bật đồng bộ `payload.content` riêng cho Hoàng đế nội kinh. Qdrant báo 21/21 point có chữ tại thời điểm nghiệm thu; so sánh trước và sau xác nhận cả 21 vector cũ giữ nguyên. Worker tiếp tục bổ sung chữ cho point mới trong mỗi lần quét. Không gửi lại job OCR hoặc embedding để backfill.
- Chưa nghiệm thu pause/resume giữa một cuốn nhiều trang. Searchable PDF, xuất theo chương và thao tác vẽ vùng OCR lại còn mở.

### Kết quả kiểm tra gần nhất trước đợt này

- Backend quick tests: 36 passed, 1 skipped, 1 deselected.
- Ruff: clean.
- MyPy: clean (53 source files).
- Frontend production build: thành công.
