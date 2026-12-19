# Kiến trúc

Hệ thống là modular monolith. FastAPI quản lý giao dịch và API; Celery thực hiện việc tốn CPU; PostgreSQL giữ dữ liệu chuẩn; Redis làm broker/result backend; Qdrant chỉ là chỉ mục có thể dựng lại; filesystem giữ binary.

Luồng tài nguyên thấp:

```text
Upload -> core worker render từng trang -> OCR worker (một model/lần)
       -> review hai lượt -> core worker chunk -> embedding worker -> Qdrant
```

API không import Paddle/FlagEmbedding ở startup. Các import AI nằm trong task. OCR và embedding dùng Compose profile riêng, không giả định chạy đồng thời. Page extraction mở một trang, lưu WebP lossless rồi giải phóng object PDFium.

Ranh giới provider cho phép thay Paddle/Tesseract, BGE-M3, filesystem hoặc Qdrant mà không đổi business rule. Quality gate nằm ở service độc lập và luôn kiểm PostgreSQL trước upsert.

Rủi ro: BGE-M3 CPU có thể vượt RAM 4 GB; mixed-language multi-pass tốn thời gian; layout dọc/phức tạp cần benchmark thực. Xem trạng thái chưa hoàn tất trong `IMPLEMENTATION_STATUS.md`.

