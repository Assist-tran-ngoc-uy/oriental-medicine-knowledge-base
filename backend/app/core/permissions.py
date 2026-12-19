BOOKS_READ = "books:read"
BOOKS_WRITE = "books:write"
JOBS_RUN = "jobs:run"
OCR_EDIT = "ocr:edit"
OCR_REVIEW = "ocr:review"
TERMINOLOGY_WRITE = "terminology:write"
GROUND_TRUTH_WRITE = "ground_truth:write"
BENCHMARK_RUN = "benchmark:run"
USERS_MANAGE = "users:manage"

DEFAULT_ROLES: dict[str, list[str]] = {
    "admin": ["*"],
    "editor": [BOOKS_READ, BOOKS_WRITE, JOBS_RUN, OCR_EDIT, TERMINOLOGY_WRITE],
    "reviewer": [BOOKS_READ, OCR_EDIT, OCR_REVIEW, GROUND_TRUTH_WRITE],
    "viewer": [BOOKS_READ],
}


def has_permission(permissions: list[str], required: str) -> bool:
    return "*" in permissions or required in permissions
