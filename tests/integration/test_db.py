"""Tests of the database connection against a real PostgreSQL."""

from time import monotonic

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from quantum_tasks.config import Settings
from quantum_tasks.database import create_db_engine, time_limited_connection

SLEEP = text("SELECT pg_sleep(3)")


@pytest.fixture
def settings(engine):
    return Settings(database_url=engine.url.render_as_string(hide_password=False))


def test_query_without_an_answer_is_given_up(settings, monkeypatch):
    """Otherwise a server that hangs would block the API and the workers indefinitely."""
    engine = create_db_engine(settings)
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    monkeypatch.setattr(time_limited_connection, "QUERY_LIMIT_SECONDS", 0.5)
    started = monotonic()

    # The type of error that the API answers with a 503, and that the worker retries.
    with pytest.raises(OperationalError, match="did not answer within"):
        with engine.connect() as conn:
            conn.execute(SLEEP)

    assert monotonic() - started < 2
    # The next query gets a new connection, not the late answer.
    with engine.connect() as conn:
        assert conn.execute(text("SELECT 42")).scalar_one() == 42
    engine.dispose()


# def test_scripts_and_migrations_may_take_longer(settings, monkeypatch):
#     monkeypatch.setattr(time_limited_connection, "QUERY_LIMIT_SECONDS", 0.5)
#     engine = create_db_engine(settings, limit_queries=False)
#     with engine.connect() as conn:
#         conn.execute(text("SELECT pg_sleep(1)"))
#     engine.dispose()
