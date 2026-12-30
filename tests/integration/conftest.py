"""Fixtures shared by the integration tests."""

import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from all_repositories import AllRepositories
from pika import URLParameters
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from quantum_tasks.messaging import broker

ROOT = Path(__file__).parents[2]


@pytest.fixture(scope="session")
def engine():
    """A migrated test database. These tests delete all its data."""
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.fail("Set TEST_DATABASE_URL to run the integration tests.")
    # Protects a real database from being emptied by mistake.
    if not (make_url(url).database or "").endswith("_test"):
        pytest.fail("The database in TEST_DATABASE_URL must have a name ending in _test.")

    # Migrations read DATABASE_URL, so point it at the test database meanwhile.
    with pytest.MonkeyPatch.context() as env:
        env.setenv("DATABASE_URL", url)
        command.upgrade(Config(ROOT / "alembic.ini"), "head")

    engine = create_engine(url)
    yield engine
    engine.dispose()


@pytest.fixture
def repo(engine):
    """A repository on empty tables, so that tests cannot affect each other."""
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE tasks, outbox"))
    return AllRepositories(engine)


@pytest.fixture(scope="session")
def rabbitmq_url():
    """A RabbitMQ virtual host for tests. These tests delete its task queue."""
    url = os.environ.get("TEST_RABBITMQ_URL")
    if not url:
        pytest.fail("Set TEST_RABBITMQ_URL to run the integration tests.")
    # Protects a real queue from being emptied by mistake.
    if not URLParameters(url).virtual_host.endswith("_test"):
        pytest.fail("The virtual host in TEST_RABBITMQ_URL must have a name ending in _test.")
    return url


@pytest.fixture
def rabbitmq(rabbitmq_url):
    """A connection with an empty task queue."""
    connection = broker.connect(rabbitmq_url)
    connection.channel().queue_purge(broker.TASK_QUEUE)
    yield connection
    connection.close()
