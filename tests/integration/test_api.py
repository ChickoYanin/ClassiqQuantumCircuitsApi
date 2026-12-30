"""Tests of the two task endpoints against a real PostgreSQL.

There is no worker yet, so the tests finish tasks through the repository.
"""

from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from quantum_tasks.api.app import create_app
from quantum_tasks.config import ApiSettings

# Only needed by the tests that are commented out:
# from sqlalchemy import text
# from sqlalchemy.exc import ProgrammingError

PENDING = {"status": "pending", "message": "Task is still in progress."}


@pytest.fixture
def client(engine, repo):
    url = engine.url.render_as_string(hide_password=False)
    with TestClient(create_app(ApiSettings(database_url=url))) as client:
        yield client


@pytest.fixture
def task_id(client):
    return client.post("/tasks", json={"qc": "circuit"}).json()["task_id"]


def test_submit(client, repo):
    """The response matches the assignment, and the circuit is stored unchanged."""
    qc = 'OPENQASM 3.0;\ninclude "stdgates.inc";\n// π ✓\n'

    response = client.post("/tasks", json={"qc": qc})

    assert response.status_code == 202
    body = response.json()
    task_id = body.pop("task_id")
    assert body == {"message": "Task submitted successfully."}
    assert repo.claim(UUID(task_id), lease_seconds=30).qc == qc


def test_queued_and_running_tasks_are_both_pending(client, repo, task_id):
    """The assignment has one status for "not finished yet"."""
    assert client.get(f"/tasks/{task_id}").json() == PENDING

    repo.claim(UUID(task_id), lease_seconds=30)

    response = client.get(f"/tasks/{task_id}")
    assert response.status_code == 200
    assert response.json() == PENDING


def test_completed_task(client, repo, task_id):
    repo.complete(repo.claim(UUID(task_id), lease_seconds=30), {"00": 500, "11": 524})

    response = client.get(f"/tasks/{task_id}")

    assert response.status_code == 200
    assert response.json() == {"status": "completed", "result": {"00": 500, "11": 524}}


def test_failed_task(client, repo, task_id):
    """Not in the assignment: the circuit was accepted but could not be run."""
    repo.fail(repo.claim(UUID(task_id), lease_seconds=30), "Invalid circuit.")

    response = client.get(f"/tasks/{task_id}")

    assert response.status_code == 200
    assert response.json() == {"status": "failed", "message": "Invalid circuit."}


@pytest.mark.parametrize("unknown_id", [str(uuid4()), "12345"], ids=["unknown", "malformed"])
def test_task_not_found(client, unknown_id):
    """A malformed ID cannot belong to a task either, so it gets the same answer."""
    response = client.get(f"/tasks/{unknown_id}")

    assert response.status_code == 404
    assert response.json() == {"status": "error", "message": "Task not found."}


# def test_database_errors_do_not_contain_the_circuit(client, engine):
#     """These errors are logged, and by default SQLAlchemy adds the submitted values to them."""
#     with engine.begin() as conn:
#         conn.execute(text("ALTER TABLE tasks RENAME TO hidden"))
#     try:
#         with pytest.raises(ProgrammingError) as error:
#             client.post("/tasks", json={"qc": "secret circuit"})
#     finally:
#         with engine.begin() as conn:
#             conn.execute(text("ALTER TABLE hidden RENAME TO tasks"))
#
#     assert "INSERT INTO tasks" in str(error.value)
#     assert "secret circuit" not in str(error.value)


# def test_ready_when_the_database_is_reachable(client):
#     assert client.get("/health/ready").json() == {"status": "ok"}
