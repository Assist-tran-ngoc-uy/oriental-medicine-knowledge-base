"""Separate processing, review, and indexing state for OCR pipeline."""

import sqlalchemy as sa
from alembic import op

revision = "0004_ocr_pipeline_statuses"
down_revision = "0003_user_token_version"
branch_labels = None
depends_on = None


def _columns(table: str) -> set[str]:
    return {item["name"] for item in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        with op.get_context().autocommit_block():
            op.execute("ALTER TYPE processingstatus ADD VALUE IF NOT EXISTS 'PAUSED'")
            op.execute("ALTER TYPE reviewstatus ADD VALUE IF NOT EXISTS 'UNREVIEWED'")

    additions: dict[str, list[sa.Column[object]]] = {
        "document_pages": [
            sa.Column("issue_count", sa.Integer(), nullable=False, server_default="0")
        ],
        "ocr_validation_issues": [
            sa.Column("priority", sa.String(20), nullable=False, server_default="MEDIUM")
        ],
        "chunks": [
            sa.Column("index_status", sa.String(30), nullable=False, server_default="PENDING"),
            sa.Column("content_version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("embedding_input_hash", sa.String(64), nullable=True),
        ],
        "processing_jobs": [
            sa.Column("current_item", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("total_items", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("checkpoint", sa.JSON(), nullable=False, server_default="{}"),
        ],
    }
    for table, columns in additions.items():
        existing = _columns(table)
        with op.batch_alter_table(table) as batch:
            for column in columns:
                if column.name not in existing:
                    batch.add_column(column)

    op.create_index(
        "ix_chunks_index_status", "chunks", ["index_status"], unique=False, if_not_exists=True
    )
    op.create_index(
        "ix_chunks_embedding_input_hash",
        "chunks",
        ["embedding_input_hash"],
        unique=False,
        if_not_exists=True,
    )
    op.create_index(
        "ix_ocr_validation_issues_priority",
        "ocr_validation_issues",
        ["priority"],
        unique=False,
        if_not_exists=True,
    )


def downgrade() -> None:
    op.drop_index("ix_ocr_validation_issues_priority", table_name="ocr_validation_issues")
    op.drop_index("ix_chunks_embedding_input_hash", table_name="chunks")
    op.drop_index("ix_chunks_index_status", table_name="chunks")
    for table, names in {
        "processing_jobs": ["checkpoint", "total_items", "current_item"],
        "chunks": ["embedding_input_hash", "content_version", "index_status"],
        "ocr_validation_issues": ["priority"],
        "document_pages": ["issue_count"],
    }.items():
        existing = _columns(table)
        with op.batch_alter_table(table) as batch:
            for name in names:
                if name in existing:
                    batch.drop_column(name)

    # PostgreSQL enum values are intentionally retained; removing them is unsafe when data exists.
