"""Create documents table (schema as first created by init-db / create_all).

Revision ID: 0001
Revises:
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "documents",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("source_doc_id", sa.String(128), nullable=False),
        sa.Column("ticker", sa.String(16), nullable=True),
        sa.Column("cik", sa.String(16), nullable=True),
        sa.Column("form_type", sa.String(16), nullable=False),
        sa.Column("fiscal_year", sa.Integer(), nullable=True),
        sa.Column("fiscal_period", sa.String(8), nullable=True),
        sa.Column("filing_date", sa.Date(), nullable=True),
        sa.Column("url", sa.String(512), nullable=True),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("dataset", sa.String(64), nullable=False),
        sa.Column("storage_path", sa.String(512), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("num_chunks", sa.Integer(), nullable=False),
        sa.Column("error", sa.String(1024), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("source", "source_doc_id", name="uq_source_doc"),
    )
    op.create_index("ix_documents_ticker", "documents", ["ticker"])


def downgrade() -> None:
    op.drop_index("ix_documents_ticker", table_name="documents")
    op.drop_table("documents")
