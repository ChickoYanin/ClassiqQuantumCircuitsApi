"""Alembic entry point. Migrations always run against a live database."""

from logging.config import fileConfig

from alembic import context

from quantum_tasks.config import Settings
from quantum_tasks.database import create_db_engine, metadata

if context.is_offline_mode():
    raise SystemExit("Offline (--sql) migrations are not supported.")

fileConfig(context.config.config_file_name, disable_existing_loggers=False)

with create_db_engine(Settings(), limit_queries=False).connect() as connection:
    context.configure(connection=connection, target_metadata=metadata)
    with context.begin_transaction():
        context.run_migrations()
