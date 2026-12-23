"""Alembic environment: migrates ``db.ModelBase.metadata`` (the OG-RAG tables included) on ``API_DATABASE_URL``.

Runs synchronously: the psycopg driver of the async URL works without asyncio too.

https://alembic.sqlalchemy.org/en/latest/autogenerate.html

**WARNING:** renamed columns autogen as DROP + ADD => data loss.
"""

from logging.config import fileConfig

from alembic import context
from alembic.runtime.migration import MigrationContext
from pgvector.sqlalchemy import Vector
from sqlalchemy import Column, Engine, MetaData, create_engine, pool
from sqlalchemy.types import TypeEngine

from config.settings import get_settings
from db.models import ModelBase  # registers models
from db.session import get_database_url

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata: MetaData = ModelBase.metadata

URL: str = config.get_main_option("sqlalchemy.url") or get_database_url(get_settings())


def run_migrations_offline() -> None:
    """Emit SQL instead of running it (``alembic upgrade head --sql``)."""
    context.configure(url=URL, target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def compare_type(
    context: MigrationContext,
    inspected_column: Column[object],
    metadata_column: Column[object],
    inspected_type: TypeEngine[object],
    metadata_type: TypeEngine[object],
) -> bool | None:
    """Ignores a different vector size: the worker resizes the column when ``EMBEDDING_DIMENSIONS`` changes."""
    if isinstance(inspected_type, Vector) and isinstance(metadata_type, Vector):
        return False
    return None


def run_migrations_online() -> None:
    engine: Engine = create_engine(URL, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=compare_type,
        )
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
