# Backup và restore

Backup nhất quán gồm PostgreSQL dump, storage filesystem và Qdrant snapshot/volume. Tạm dừng worker trước backup quan trọng để tránh checkpoint nửa chừng. Kiểm checksum manifest sau copy.

Restore PostgreSQL trước, storage tiếp theo, Qdrant sau. Nếu Qdrant mất/hỏng, không cần OCR lại: chạy reindex từng book từ chunk/source verified trong PostgreSQL. Không index record `STALE`/`BLOCKED`.

