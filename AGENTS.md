# Hướng dẫn cho coding agent

- Đọc `README.md`, `docs/ARCHITECTURE.md`, `docs/OCR_PIPELINE.md` và `docs/IMPLEMENTATION_STATUS.md` trước khi sửa.
- Không làm mất raw OCR, candidate, attempt, revision, Ground Truth hoặc audit history.
- Không cho phép `RAW -> VERIFIED`; mọi thay đổi OCR phải thu hồi chunk/vector liên quan.
- PostgreSQL là source of truth. Qdrant có thể xóa và dựng lại từ dữ liệu đã xác minh.
- Không load model trong API/core worker. OCR và embedding thuộc queue/profile riêng, concurrency mặc định 1.
- Không dùng dịch vụ trả phí/API key trong luồng mặc định.
- Mọi schema change cần migration; mọi bug quality gate cần regression test.
- Không tự sửa dữ liệu y học, không tự điền ký tự không đọc được, không dùng confidence như xác suất chính xác.
- Trước handoff: chạy pytest, Ruff, MyPy, frontend build; cập nhật `docs/IMPLEMENTATION_STATUS.md` bằng kết quả thật.

