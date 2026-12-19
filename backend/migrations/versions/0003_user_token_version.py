"""Add user token version for JWT revocation."""

import sqlalchemy as sa
from alembic import op

revision = "0003_user_token_version"
down_revision = "0002_advanced_ocr_qa"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    columns = {item["name"] for item in sa.inspect(bind).get_columns("users")}
    if "token_version" not in columns:
        with op.batch_alter_table("users") as batch:
            batch.add_column(
                sa.Column("token_version", sa.Integer(), nullable=False, server_default="0")
            )


def downgrade() -> None:
    bind = op.get_bind()
    columns = {item["name"] for item in sa.inspect(bind).get_columns("users")}
    if "token_version" in columns:
        with op.batch_alter_table("users") as batch:
            batch.drop_column("token_version")
