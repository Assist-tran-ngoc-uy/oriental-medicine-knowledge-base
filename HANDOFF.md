# HANDOFF — OCR sách end-to-end

Ngày bắt đầu: 2026-12-18

## Yêu cầu đang thực hiện (gộp hai change request)

1. Hoàn thiện OCR thực tế: upload PDF → phân tích text layer/render trang → preprocessing/layout → PP-OCRv5 CPU multi-pass → validation → PostgreSQL → review → export.
2. Business rule ưu tiên cao hơn: **Index First – Review Later**. Sau validation phải tiếp tục parsing/chunking/embedding/Qdrant mà không đợi review; review queue chạy song song và sửa nội dung chỉ incremental reindex.

Yêu cầu thứ hai ghi đè phần “tạm chưa tích hợp embedding/vector” của yêu cầu đầu. Knowledge Graph và chatbot vẫn ngoài scope. Không xóa chức năng cũ.

## Trạng thái môi trường

- Frontend: http://localhost:5173
- Backend/OpenAPI: http://localhost:8000 / http://localhost:8000/docs
- Docker Compose dùng các profile `core`, `ocr` và `embedding`. Với khoảng 4 GB RAM Docker, chạy lần lượt hai worker AI khi xử lý sách lớn.
- Admin local: `admin@example.local`; mật khẩu nằm trong `.env` local, không ghi lại ở tài liệu bàn giao.
- Migration PostgreSQL đã áp dụng: `0005_book_file_dedup_scope`.

## Kết quả để kiểm tra ngay

- Mở frontend, chọn **Kiểm duyệt OCR**, sau đó chọn **E2E OCR Việt Hán 20261218-095053**. ID sách là `c400828d-84c6-48cc-8bf6-dab6a94c2ae5`.
- PDF ảnh mẫu nằm tại `storage/fixtures/real-ocr-vi-han-image-only.pdf`. Kết quả OCR độc lập ở `storage/fixtures/real-ocr-result.json` và báo cáo API live ở `storage/fixtures/e2e-live-report.json`.
- API live đã xác nhận upload PDF, render 2250 × 1375, PP-OCRv5 CPU, ứng viên đa pass, polygon, trường số và chuỗi PROCESS → OCR → CHUNK → job EMBED. TXT UTF-8 và JSON xuất thành công.
- Sau restart, API vẫn trả ảnh trang và 11 dòng OCR. Tọa độ đều nằm trong kích thước ảnh. Các dấu tiếng Việt còn sai ở bản OCR thô.
- BGE-M3 local CPU đã encode thật, trả 1024 thành phần dense và sparse weights. Xác minh trên Qdrant và chế độ tìm kiếm dùng `backend/scripts/check_saved_ocr.py`.
- Tự động hóa trình duyệt bị Windows chặn khi khởi tạo với mã 1920. Kiểm thử API live không thay thế duyệt UI end-to-end.

## Chạy lại kiểm tra

### Lập chỉ mục trong khi OCR đang chạy

Sách **Hoàng đế nội kinh** đã bật lập chỉ mục theo trang trên job OCR
`ceba3945-3adf-453c-af70-26c85ef296e4`. Worker `worker-page-index` đọc kết quả đã
commit trong PostgreSQL, chia từng trang và xếp các chunk mới cho worker embedding.
Khâu này chạy song song với OCR. Cờ bật được lưu trên job OCR nên tiếp tục sau
khi khởi động lại Docker. Không cần gửi thêm job CHUNK toàn sách cho lượt này.

```powershell
docker compose --profile core up -d --build worker-page-index
docker compose --profile core logs --tail=30 worker-page-index
```

Để bật cho một lượt OCR khác, dùng
`docker compose --profile core exec -T worker-page-index python -m app.workers.page_indexer --enable <OCR_JOB_ID>`.
Chọn **Research** khi muốn tìm cả đoạn không chắc chắn. Hàng đợi **Review Queue**
giữ dấu nghi ngờ và liên kết đến trang. Khi kiểm tra vận hành, đối chiếu số chunk
`INDEXED` với số point trong Qdrant theo `book_id`.

### Hiển thị chữ OCR trong Qdrant

Với sách được bật riêng, `worker-page-index` đồng bộ `Chunk.content` từ PostgreSQL
vào `payload.content`. Tác vụ chỉ cập nhật payload khi point đã lập chỉ mục và
mã sách, phiên bản, content hash khớp dữ liệu gốc. Mỗi lần quét cũng lấy các point
vừa được ghi. Không cần tải lại PDF hay chạy lại OCR/embedding để bổ sung trường.

```powershell
docker compose --profile core exec -T worker-page-index python -m app.workers.page_indexer --publish-content <OCR_JOB_ID>
```

Chỉ bật cho sách được yêu cầu công bố chữ trong Qdrant. Chữ vẫn mang nhãn kiểm
duyệt của đoạn; cờ này không thay đổi trạng thái hoặc dữ liệu nguồn.

### Kiểm thử lại toàn bộ luồng

```powershell
docker compose --profile core --profile ocr up -d backend frontend worker-core worker-ocr
docker compose --profile core --profile ocr run --rm -v .\backend:/app worker-ocr python scripts/smoke_test_real_ocr.py
docker compose --profile core run --rm -v .\backend:/app backend python scripts/live_e2e_ocr.py
docker compose --profile core --profile embedding up -d worker-embedding
docker compose --profile core run --rm -v .\backend:/app backend python scripts/check_saved_ocr.py
```

Chạy kiểm tra chỉ mục sau khi job EMBED hoàn tất. Đọc `PROGRESS.md` để biết nghiệm thu nào còn mở. Trước khi tái OCR sách đã có kết quả, cần chắc là image OCR đã được rebuild với code đánh số attempt liên tục.

## Những gì đã có trước đợt OCR E2E

- Upload/checksum, PDFium render, text-layer quality, PP-OCRv5/Tesseract provider, multi-pass, candidate/diff/coverage/critical-field persistence.
- Review UI 3 cột cơ bản, optimistic locking, quy trình hai reviewer.
- Auth/RBAC và JWT refresh/revoke.
- 36 test nhanh đạt; MyPy và Ruff sạch trước khi bắt đầu đợt này.

## Audit ban đầu cần xác minh/hoàn thiện

- Queue routing thật cho `PROCESS`/`OCR` và worker OCR.
- Tái sử dụng text layer chất lượng thay vì OCR ảnh không cần thiết.
- Layout/block persistence và mapping bbox chuẩn.
- Progress realtime, pause/resume, retry từng trang, resume sau restart.
- API/export TXT/Markdown/JSON/searchable PDF.
- UI chọn toàn bộ/khoảng trang/một trang, trạng thái/thumbnail/issues/candidate diff/history.
- Tách processing/review/index status; bỏ verified-only indexing gate.
- Auto-chain OCR → chunk → embedding → Qdrant và chịu được Qdrant offline.
- Review Queue priority/filter/deep-link; incremental reindex và search ba mode.
- E2E thật với PDF fixture và PP-OCRv5 model local CPU.

## Quy tắc tiếp tục

1. Đọc `PROGRESS.md` và file này trước.
2. Không xóa embedding/Qdrant/chunking cũ; nối chúng vào auto-pipeline theo Index First – Review Later. Không thay Knowledge Graph.
3. Mỗi lát cắt phải có migration nếu đổi schema, test backend, build frontend và cập nhật `PROGRESS.md`.
4. Không dùng mock để tuyên bố OCR thật đã đạt; ghi rõ nếu model/E2E còn bị chặn.

