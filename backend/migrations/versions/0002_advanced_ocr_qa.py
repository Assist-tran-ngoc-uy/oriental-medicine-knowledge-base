"""Advanced OCR quality assurance schema and states."""

from alembic import op

from app.database.base import Base
from app.models import entities  # noqa: F401

revision = "0002_advanced_ocr_qa"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    connection = op.get_bind()
    if connection.dialect.name == "postgresql":
        for value in ("RAW", "VALIDATING", "NEEDS_RETRY", "NEEDS_REVIEW", "NEEDS_SECOND_REVIEW", "UNCERTAIN", "SUPERSEDED"):
            op.execute(f"ALTER TYPE reviewstatus ADD VALUE IF NOT EXISTS '{value}'")
    Base.metadata.create_all(bind=connection, checkfirst=True)


def downgrade() -> None:
    # Dữ liệu QA là audit history; downgrade không tự động xóa để tránh mất truy nguyên.
    pass
