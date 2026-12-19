"""Scope uploaded-file deduplication to an edition, while sharing physical storage safely."""

import sqlalchemy as sa
from alembic import op

revision = "0005_book_file_dedup_scope"
down_revision = "0004_ocr_pipeline_statuses"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    indexes = {item["name"]: item for item in inspector.get_indexes("book_files")}
    constraints = {
        item["name"]: item
        for item in inspector.get_unique_constraints("book_files")
        if item.get("name")
    }
    composite_exists = any(
        set(item.get("column_names") or []) == {"edition_id", "sha256"}
        for item in constraints.values()
    )

    if bind.dialect.name == "sqlite":
        sha_index = indexes.get("ix_book_files_sha256")
        needs_rebuild = (
            "uq_book_files_storage_path" in constraints
            or bool(sha_index and sha_index.get("unique"))
            or not composite_exists
        )
        if needs_rebuild:
            with op.batch_alter_table("book_files", recreate="always") as batch:
                if "uq_book_files_storage_path" in constraints:
                    batch.drop_constraint("uq_book_files_storage_path", type_="unique")
                if sha_index and sha_index.get("unique"):
                    batch.drop_index("ix_book_files_sha256")
                if not composite_exists:
                    batch.create_unique_constraint(
                        "uq_book_files_edition_sha256", ["edition_id", "sha256"]
                    )
                if not sha_index or sha_index.get("unique"):
                    batch.create_index("ix_book_files_sha256", ["sha256"], unique=False)
        return

    if "uq_book_files_storage_path" in constraints:
        op.drop_constraint("uq_book_files_storage_path", "book_files", type_="unique")
    elif "uq_book_files_storage_path" in indexes:
        op.drop_index("uq_book_files_storage_path", table_name="book_files")
    sha_index = indexes.get("ix_book_files_sha256")
    if sha_index and sha_index.get("unique"):
        op.drop_index("ix_book_files_sha256", table_name="book_files")
        op.create_index("ix_book_files_sha256", "book_files", ["sha256"], unique=False)
    if not composite_exists:
        op.create_unique_constraint(
            "uq_book_files_edition_sha256", "book_files", ["edition_id", "sha256"]
        )


def downgrade() -> None:
    # Re-introducing global uniqueness can fail after legitimate cross-book reuse.
    # Keep the safer scoped constraint during downgrade rather than deleting user data.
    pass
