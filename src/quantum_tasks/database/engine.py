"""Connecting to PostgreSQL."""

from sqlalchemy import Engine, create_engine, event

from quantum_tasks.config import Settings
from quantum_tasks.database.time_limited_connection import TimeLimitedConnection


def create_db_engine(settings: Settings, limit_queries: bool = True) -> Engine:
    """Migrations and scripts may take long, so they turn off the time limit for queries."""
    engine = create_engine(
        settings.database_url.get_secret_value(),
        # Replaces connections that died in a database restart.
        pool_pre_ping=True,
        # Keeps circuits out of error messages, and so out of the logs.
        hide_parameters=True,
        connect_args={"connect_timeout": 5},
    )
    if limit_queries:

        @event.listens_for(engine, "do_connect")
        def connect(_dialect, _record, args, options):
            return TimeLimitedConnection.connect(*args, **options)

    return engine
