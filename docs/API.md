# API

Prefix `/api/v1`, Bearer JWT. OpenAPI tại `/docs`.

Nhóm chính: `/auth`, `/books`, `/pages`, `/ocr-lines`, `/chunks`, `/terminology`, `/search`, `/jobs`. QA bổ sung `/pages/{id}/qa`, `/ground-truth/datasets`, `/quality/metrics`.

Ví dụ sửa OCR với optimistic lock:

```json
{
  "corrected_text": "Thận khí thịnh",
  "version": 3,
  "review_status": "NEEDS_SECOND_REVIEW",
  "verify_critical_fields": false
}
```

`409` được trả nếu version cũ, state transition sai hoặc cùng người cố duyệt cả hai lượt. Upload dùng multipart `file`. Job endpoint trả `202`; client theo dõi `/jobs/{id}`.


## Thuật ngữ: import/export

- `GET /terminology/export?format=json|csv`: JSON dạng `{"exported_at", "items": [...]}`. CSV gồm các cột `canonical_name,hanzi,pronunciation,term_type,description,source,aliases,verified`, alias ngăn cách bằng `|`.
- `POST /terminology/import?dry_run=true|false`: multipart `file` (`.csv` hoặc `.json`). Trả `{dry_run, created, updated, unchanged, errors}`. Có lỗi thì trả `422` và không ghi gì. Mục import luôn `verified=false`; mục đã xác minh không bị ghi đè.

## Benchmark OCR

- `POST /ground-truth/datasets/{id}/benchmark-runs` body `{"split": "EVALUATION", "note": null}`: trả `201` với `summary` (MEAN theo dimension) và `samples`. Trả `409` nếu bộ chưa khóa hoặc không có mẫu.
- `GET /ground-truth/datasets/{id}/benchmark-runs`, `GET /benchmark-runs/{id}?include_samples=true`.
- `GET /quality/metrics`: trung bình của run gần nhất (`run_id`, `model_name`, `split`); `available=false` nếu chưa có run.

## Chưa có

Phân quyền theo role, quản lý user, `/auth/refresh` và thu hồi token đã được triển khai; xem `docs/TODO_AUTH_RBAC.md`.
