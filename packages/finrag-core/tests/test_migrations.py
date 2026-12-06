"""Migrations must produce exactly the schema the models describe."""

from datetime import date

import sqlalchemy as sa
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from finrag_core.db.migrate import upgrade
from finrag_core.db.models import Base


def _url(tmp_path) -> str:
    return f"sqlite:///{tmp_path / 'm.db'}"


def test_head_matches_models(tmp_path):
    upgrade(database_url=_url(tmp_path))
    engine = sa.create_engine(_url(tmp_path))
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert diff == [], f"models and migrations differ; add a migration: {diff}"


def test_0002_upgrades_existing_rows(tmp_path):
    url = _url(tmp_path)
    upgrade("0001", database_url=url)
    engine = sa.create_engine(url)
    with engine.begin() as conn:
        conn.execute(
            sa.text(
                "INSERT INTO documents (source, source_doc_id, form_type, content_hash, dataset,"
                " storage_path, status, num_chunks, filing_date)"
                " VALUES ('sec_edgar', 'acc-1', '10-K', 'h', '10K_REPORT', 'p', 'fetched', 0,"
                " '2026-11-23')"
            )
        )
    upgrade(database_url=url)
    with engine.connect() as conn:
        row = conn.execute(sa.text("SELECT content_type, company_name, filing_date FROM documents"))
        content_type, company, filed = row.one()
    assert (content_type, company) == ("text/html", None)
    assert filed == str(date(2026, 11, 23))
