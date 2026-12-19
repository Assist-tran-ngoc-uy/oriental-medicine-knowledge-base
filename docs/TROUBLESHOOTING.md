# Xử lý sự cố

- Docker báo thiếu `.env`: `Copy-Item .env.example .env` rồi sửa secret.
- Worker OCR hết RAM: dùng mobile models, concurrency 1, OCR ít trang, dừng embedding worker.
- BGE-M3 hết RAM: giảm batch về 1 hoặc dùng profile model nhỏ với collection riêng.
- Job đứng: kiểm `docker compose logs worker-core worker-ocr`; task ack late và checkpoint trang cho phép retry.
- Hybrid trả 503: embedding worker/Qdrant chưa chạy hoặc model chưa tải.
- Chunk không index: xem critical field, UNCERTAIN/source mapping và `vector_index_records.status`.
- Bounding box lệch: kiểm `document_pages.transform`, DPI và kích thước ảnh gốc.

