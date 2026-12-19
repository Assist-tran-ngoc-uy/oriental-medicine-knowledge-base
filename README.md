# Oriental Medicine Knowledge Base

Kho tri thức Đông y self-hosted, ưu tiên chất lượng OCR và khả năng truy nguyên. Phase 1 cung cấp upload PDF/ảnh, xử lý từng trang, OCR nhiều pass, kiểm duyệt hai lượt, chunk theo loại sách, embedding local, Qdrant hybrid search và nguồn ngược tới bounding box.

## Yêu cầu máy

- Windows 10/11, Docker Desktop chạy Linux containers.
- Tối thiểu 4 GB RAM Docker và khoảng 20 GB trống. Với 4 GB, **không chạy OCR và embedding đồng thời**.
- PowerShell 7 được khuyến nghị. Python/Node trên host không bắt buộc.

PyMuPDF không được dùng trong pipeline mặc định vì AGPL/commercial dual license. Dự án dùng `pypdfium2` (Apache-2.0/BSD-3-Clause và license phụ thuộc PDFium). PaddleOCR và Qdrant client dùng Apache-2.0. Khi phân phối binary, phải kèm license của PDFium và các dependency.

## Khởi động trên Windows PowerShell

```powershell
Copy-Item .env.example .env
# Sửa SECRET_KEY và BOOTSTRAP_ADMIN_PASSWORD trong .env trước lần chạy đầu.
docker compose --profile core build
docker compose --profile core up -d postgres redis qdrant
docker compose --profile core run --rm backend alembic upgrade head
docker compose --profile core up -d backend frontend worker-core
```

Mở `http://localhost:5173`. OpenAPI: `http://localhost:8000/docs`.

### Tải model OCR

Model chỉ được tải khi chạy lệnh setup hoặc worker OCR, không tải khi API khởi động.

```powershell
docker compose --profile ocr build worker-ocr
docker compose --profile ocr run --rm worker-ocr python scripts/download_ocr_models.py
docker compose --profile core --profile ocr up -d worker-ocr
```

PP-OCRv5 dùng API 3.x hiện hành: `PaddleOCR(..., ocr_version="PP-OCRv5").predict(path)`. Fallback Tesseract có gói `vie`, `chi_sim`, `chi_tra` trong image OCR.

### Tải model embedding

```powershell
docker compose --profile embedding build worker-embedding
docker compose --profile embedding run --rm worker-embedding python scripts/download_embedding_model.py
docker compose --profile core --profile embedding up -d worker-embedding
```

BGE-M3 cần nhiều RAM. Trên máy 4 GB, dừng worker OCR trước:

```powershell
docker compose stop worker-ocr
docker compose --profile embedding up -d worker-embedding
```

Profile nhẹ có thể đặt `EMBEDDING_MODEL=intfloat/multilingual-e5-small` và collection/dimension riêng; không trộn vector khác model. Adapter dense-only cho model nhẹ cần được bật trước khi dùng trong production; trạng thái hiện tại được ghi tại `docs/IMPLEMENTATION_STATUS.md`.

## Luồng sử dụng

1. Đăng nhập bằng tài khoản bootstrap trong `.env`.
   Admin có thể tạo tài khoản `editor`, `reviewer`, `viewer` tại **Thiết lập hệ thống**. Hai lượt duyệt phải do hai reviewer khác nhau thực hiện.
2. Tạo hồ sơ sách và ấn bản tại **Thư viện sách**.
3. Upload PDF/JPG/PNG/TIFF. Server kiểm magic bytes, checksum và giới hạn dung lượng.
4. Chọn **Phân tích** để render từng trang và kiểm text layer.
5. Gửi job OCR. Mỗi candidate/pass được giữ nguyên; không ghi đè lịch sử.
6. Ở **Kiểm duyệt OCR**, reviewer thứ nhất đưa dòng sang `NEEDS_SECOND_REVIEW`; reviewer khác mới được `VERIFIED`.
7. Xác minh riêng trường liều lượng, đơn vị, phủ định và thuật ngữ y học.
8. Chạy chunking. Chunk không qua quality gate không được index.
9. Chạy embedding/reindex bằng worker embedding.
10. Tìm bằng keyword hoặc hybrid. Điểm hiển thị là điểm xếp hạng, không phải xác suất đúng.

## Chạy test, lint, type check và build

```powershell
docker build --target test -t oriental-medicine-kb-test .\backend
docker run --rm oriental-medicine-kb-test
docker run --rm oriental-medicine-kb-test ruff check app tests
docker run --rm oriental-medicine-kb-test mypy app
docker build -t oriental-medicine-kb-frontend .\frontend
```

Test model thật tách riêng vì cần model/dung lượng:

```powershell
docker compose --profile ocr run --rm -e RUN_MODEL_TESTS=1 worker-ocr pytest -m model
```

Không có benchmark giả. Dashboard metric trả `available=false` nếu chưa khóa Ground Truth và chạy benchmark.

Chạy benchmark trên bộ Ground Truth đã khóa (chấm OCR đã lưu, không chạy model):

```powershell
docker compose --profile core run --rm backend python scripts/run_benchmark.py <dataset_id>
```

## Backup và restore

```powershell
.\scripts\backup.ps1 -OutputDirectory .\storage\exports\backup-$(Get-Date -Format yyyyMMdd-HHmmss)
.\scripts\restore.ps1 -BackupDirectory .\storage\exports\backup-20261218-120000
```

`restore.ps1` hỏi xác nhận (gõ `RESTORE`), hoặc thêm `-Force` để bỏ qua. Sau restore PostgreSQL nhưng mất Qdrant, chạy `POST /api/v1/books/{id}/reindex`; hệ thống dựng lại vector từ chunk/source đã xác minh, không OCR lại.

## Cấu trúc và tài liệu

- `backend/`: FastAPI, SQLAlchemy, Celery, provider và test.
- `frontend/`: React/Vite/Tailwind admin UI.
- `storage/`: tệp gốc, trang, crop, model và export; không lưu base64 trong DB.
- `docs/`: kiến trúc, OCR QA, database, security và vận hành.
- `scripts/`: tải model, backup/restore và benchmark.

Xem [trạng thái triển khai](docs/IMPLEMENTATION_STATUS.md) trước khi dùng với dữ liệu y khoa thực tế.

