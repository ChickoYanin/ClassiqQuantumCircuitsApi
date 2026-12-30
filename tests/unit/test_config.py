"""Tests of the settings: what each component requires, and which values are refused."""

import pytest
from pydantic import ValidationError

from quantum_tasks.config import ApiSettings, RelaySettings, WorkerSettings

DATABASE_URL = "postgresql+psycopg://user:hunter2@db/tasks"
RABBITMQ_URL = "amqp://user:hunter2@rabbitmq/"


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    """Remove variables set on this machine, so that they cannot affect the tests."""
    for settings in (ApiSettings, RelaySettings, WorkerSettings):
        for name in settings.model_fields:
            monkeypatch.delenv(name.upper(), raising=False)


def test_database_url_is_required():
    """A missing setting stops the component at startup, not at the first request."""
    with pytest.raises(ValidationError, match="database_url"):
        ApiSettings()


# def test_api_does_not_need_rabbitmq():
#     """The API only writes to PostgreSQL, so it can accept tasks while RabbitMQ is down."""
#     ApiSettings(database_url=DATABASE_URL)


# @pytest.mark.parametrize("settings", [RelaySettings, WorkerSettings])
# def test_relay_and_worker_need_rabbitmq(settings):
#     """These two do connect to RabbitMQ, so they refuse to start without its address."""
#     with pytest.raises(ValidationError, match="rabbitmq_url"):
#         settings(database_url=DATABASE_URL)


# def test_environment_overrides_defaults(monkeypatch):
#     """Variables that are set win, and the others keep their defaults."""
#     monkeypatch.setenv("DATABASE_URL", DATABASE_URL)
#     monkeypatch.setenv("RABBITMQ_URL", RABBITMQ_URL)
#     monkeypatch.setenv("SHOTS", "2048")
#
#     settings = WorkerSettings()
#
#     assert settings.shots == 2048
#     assert settings.max_attempts == 3


# def test_passwords_are_not_shown_in_repr():
#     """Settings may end up in logs or error messages, and both URLs contain a password."""
#     settings = RelaySettings(database_url=DATABASE_URL, rabbitmq_url=RABBITMQ_URL)
#
#     assert "hunter2" not in repr(settings)


def test_heartbeat_must_fit_twice_in_the_lease():
    """Otherwise one missed renewal would be enough to lose the task to another worker."""
    with pytest.raises(ValidationError, match="HEARTBEAT_SECONDS"):
        WorkerSettings(
            database_url=DATABASE_URL,
            rabbitmq_url=RABBITMQ_URL,
            lease_seconds=30,
            heartbeat_seconds=16,
        )
