# Qdrant

Collection mặc định `medical_knowledge_v1`, named vectors `dense` (Cosine, 1024, on-disk) và `sparse` (on-disk inverted index). Payload index tạo cho book/edition/content type/language/review status.

PostgreSQL là source of truth. Sửa OCR đánh dấu record `STALE`, thu hồi chunk verified và search luôn đối chiếu trạng thái PostgreSQL. Reindex có thể phục hồi Qdrant mà không OCR lại. Dùng snapshot Qdrant cùng backup PostgreSQL để rút ngắn thời gian phục hồi.

