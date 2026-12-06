"""Run Alembic migrations from code. The migration scripts ship inside the
package (finrag_core/db/migrations), so any service can apply them."""

from pathlib import Path

from alembic import command
from alembic.config import Config

from finrag_core.config import get_settings

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


def alembic_config(database_url: str | None = None) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    # Escape % so ConfigParser interpolation doesn't choke on URL-encoded passwords.
    url = database_url or get_settings().database_url
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


def upgrade(revision: str = "head", database_url: str | None = None) -> None:
    command.upgrade(alembic_config(database_url), revision)


def stamp(revision: str, database_url: str | None = None) -> None:
    command.stamp(alembic_config(database_url), revision)
