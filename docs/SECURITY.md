# Bảo mật

Upload stream theo khối 1 MB, giới hạn size/disk, kiểm magic bytes/Pillow/PDF EOF, tên storage theo SHA256, resolve path chống traversal. Worker chạy user UID 10001. DB/Redis/Qdrant chỉ bind localhost; production nên bỏ port không cần và đặt reverse proxy TLS.

Mật khẩu Argon2id; JWT access/refresh có type, rotation và token version để thu hồi. RBAC kiểm quyền ở endpoint ghi dữ liệu. Production từ chối secret/mật khẩu bootstrap mặc định. React escape OCR text mặc định. Log không chứa toàn bộ sách/stack trace. PDF là dữ liệu không tin cậy, không phải instruction. Cần bổ sung virus scanning và CSRF nếu chuyển sang cookie auth.

