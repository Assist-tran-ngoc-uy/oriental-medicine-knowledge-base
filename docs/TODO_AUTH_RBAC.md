# Phân quyền role và JWT refresh/revoke

Trạng thái: **đã triển khai và kiểm thử ngày 2026-12-18**.

## Kết quả

- Các endpoint ghi dữ liệu kiểm tra `Role.permissions`; thiếu quyền trả `403`.
- Login ký role thật, access/refresh token có type và `token_version` để thu hồi.
- Admin quản lý user tại API và màn hình **Thiết lập hệ thống**; đã có thể tạo hai reviewer độc lập.
- Logout, refresh rotation, đổi role/mật khẩu hoặc khóa user đều làm token cũ mất hiệu lực.

## 1. Phân quyền role và quản lý user

- Tạo `app/core/permissions.py` chứa các permission `books:read`, `books:write`, `jobs:run`, `ocr:edit`, `ocr:review`, `terminology:write`, `ground_truth:write`, `benchmark:run`, `users:manage`, cùng `has_permission()` hỗ trợ `*`.
- Role mặc định do `bootstrap_roles_and_admin()` seed (không ghi đè role đã tồn tại):
  - `admin`: `*`
  - `editor`: books read/write, jobs:run, ocr:edit, terminology:write
  - `reviewer`: books:read, ocr:edit, ocr:review, ground_truth:write
  - `viewer`: books:read
- `dependencies.py`: thêm `require_permission(perm)` và `ensure_permission(session, user, perm)`, trả `403`.
- Gán quyền cho endpoint:
  - Đọc (books, pages, ocr, chunks, terminology, search, jobs, metrics, export GT): `books:read`
  - Tạo/sửa/xóa/upload sách: `books:write`
  - process/ocr/chunk/embed/reindex/retry/cancel job: `jobs:run`
  - `PATCH /ocr-lines/{id}`: `ocr:edit`; thêm `ocr:review` khi target là `NEEDS_SECOND_REVIEW`/`VERIFIED` hoặc `verify_critical_fields=true`
  - `POST /pages/{id}/verify`: `ocr:review`
  - Ground Truth create/sample/lock: `ground_truth:write`; benchmark run: `benchmark:run`
  - Terminology create/update/import: `terminology:write`
- API user (admin, `users:manage`): `GET /users`, `POST /users` (email, password ≥ 12 ký tự, role), `PATCH /users/{id}` (role, is_active, password). Không cho admin tự khóa chính mình. Ghi `AuditLog`.
- `UserResponse` thêm `role` và `permissions`; `/auth/me` trả về để frontend ẩn nút không có quyền.

## 2. JWT refresh/revoke và migration 0003

- `users.token_version INTEGER NOT NULL DEFAULT 0`.
- Migration `0003_user_token_version`: **phải kiểm tra cột đã tồn tại** bằng `sa.inspect(bind).get_columns("users")`, vì 0001/0002 gọi `Base.metadata.create_all` theo model hiện tại nên DB mới đã có cột. Dùng `op.batch_alter_table` để chạy được trên SQLite.
- Token payload: `sub`, `typ` (`access`/`refresh`), `ver` (token_version), `jti`, `iat`, `exp`. Config `refresh_token_days` (mặc định 7).
- `get_current_user` chỉ nhận `typ=access` và `ver == user.token_version`.
- `POST /auth/refresh {refresh_token}`: trả cặp token mới.
- `POST /auth/logout`, đổi mật khẩu/role, khóa user: tăng `token_version`, thu hồi mọi phiên của user đó.
- `TokenResponse` thêm `refresh_token`, `expires_in`.
- Frontend `api/client.ts`: lưu refresh token trong `sessionStorage`; khi gặp 401 thì gọi `/auth/refresh` một lần rồi retry; nút đăng xuất gọi `/auth/logout`.

## 3. Hardening đi kèm

- Khi `APP_ENV != development`, backend từ chối khởi động nếu `SECRET_KEY` < 32 ký tự hoặc còn `change-me`, hay `BOOTSTRAP_ADMIN_PASSWORD` là giá trị mặc định.
- Production chạy bootstrap role/admin sau migration; chỉ `create_all` bị giới hạn ở development.

## Kiểm chứng đã chạy

- `tests/test_auth_rbac.py`: viewer ghi dữ liệu nhận `403`; editor không thể duyệt; hai reviewer khác nhau hoàn tất `VERIFIED`, cùng người nhận `409`.
- Refresh token không dùng như access token và ngược lại; rotation/logout làm token cũ trả `401`.
- Migration 0003 đã chạy trên DB mới đã có cột và schema cũ chưa có cột (SQLite/Alembic).
- Toàn bộ test nhanh: **36 passed**, 1 skipped, 1 deselected.
