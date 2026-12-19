# Project context

Các nguyên tắc bất biến nằm trong `AGENTS.md`. Kiến trúc là modular monolith + Celery background workers. Provider boundaries: `OCRProvider`, `EmbeddingProvider`, `StorageProvider`, `VectorStore`, `ChunkingStrategy`. Ưu tiên correctness/provenance hơn throughput. Không thêm LLM vào OCR correction hoặc parser mặc định.

