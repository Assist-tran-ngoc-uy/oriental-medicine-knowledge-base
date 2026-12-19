# Triển khai

Development dùng Compose profile `core`. Chỉ bật `ocr` khi OCR; dừng nó trước khi bật `embedding` trên máy 4 GB. Production phải đổi secret/password, TLS, backup, resource limit và không publish DB/Redis/Qdrant ra mạng công cộng.

Worker concurrency giữ 1; `max-tasks-per-child` giải phóng model/memory định kỳ. Model cache và storage là volume. Chạy migration trước backend khi nâng version.

