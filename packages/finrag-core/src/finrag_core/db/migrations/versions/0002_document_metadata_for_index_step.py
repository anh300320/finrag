"""Store the metadata the index step needs to rebuild a document from raw storage.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("documents") as batch:
        batch.add_column(sa.Column("company_name", sa.String(256), nullable=True))
        batch.add_column(sa.Column("title", sa.String(512), nullable=True))
        batch.add_column(sa.Column("period_of_report", sa.Date(), nullable=True))
        # Rows downloaded before this column existed are SEC HTML filings.
        batch.add_column(
            sa.Column("content_type", sa.String(64), server_default="text/html", nullable=False)
        )


def downgrade() -> None:
    with op.batch_alter_table("documents") as batch:
        batch.drop_column("content_type")
        batch.drop_column("period_of_report")
        batch.drop_column("title")
        batch.drop_column("company_name")
