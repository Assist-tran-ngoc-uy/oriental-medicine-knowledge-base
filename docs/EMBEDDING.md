# Embedding

Mặc định `BAAI/bge-m3`, dense 1024 + sparse lexical weights qua FlagEmbedding, CPU, batch 2. Sparse weights không được gọi là BM25. Text embedding có metadata và content hash. `embedding_versions` tách model/config/collection; đổi dimension phải tạo collection mới.

Model chỉ load trong embedding worker. Idempotency dựa trên `(chunk_id, embedding_version)` và content hash. Quality gate chạy ngay trước encode/upsert.

