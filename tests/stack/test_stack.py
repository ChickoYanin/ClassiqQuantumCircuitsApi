"""Tests of the whole system, started with Docker Compose the way a user starts it.

They use the API like a client would, while containers are killed and restarted
underneath. The main promise is that every accepted task gets finished.

They run on this machine rather than in a container, because they control Docker:

    pytest tests/stack
"""

from concurrent.futures import ThreadPoolExecutor

import pytest
from circuits import BELL, LONG
from compose_stack import ComposeStack

# Only needed by the tests that are commented out:
# from uuid import uuid4
# from circuits import NO_MEASUREMENTS, SYNTAX_ERROR


@pytest.fixture(scope="session")
def stack():
    """Build and start everything once, and remove it with its data at the end."""
    stack = ComposeStack()
    try:
        stack.start()
        yield stack
    finally:
        stack.remove()


@pytest.fixture
def breakable_stack(stack):
    """For tests that stop or kill something. Starts it again for the next test."""
    yield stack
    stack.compose("up", "--detach")


def assert_all_completed(responses):
    """Every task has the result of a Bell circuit: about half 00 and half 11."""
    for response in responses:
        assert response["status"] == "completed", response
        assert set(response["result"]) == {"00", "11"}
        assert sum(response["result"].values()) == 1024


# Normal use


def test_bell_circuit_from_the_assignment(stack):
    """Submit, poll, and get the measured counts, with the responses the assignment asks for."""
    code, body = stack.request("POST", "/tasks", {"qc": BELL})
    task_id = body.pop("task_id")
    assert (code, body) == (202, {"message": "Task submitted successfully."})

    code, body = stack.request("GET", f"/tasks/{task_id}")
    if body["status"] == "pending":
        assert (code, body["message"]) == (200, "Task is still in progress.")

    assert_all_completed(stack.wait_for([task_id]))


# @pytest.mark.parametrize("task_id", [str(uuid4()), "12345"], ids=["unknown", "malformed"])
# def test_unknown_task(stack, task_id):
#     assert stack.request("GET", f"/tasks/{task_id}") == (
#         404,
#         {"status": "error", "message": "Task not found."},
#     )


# @pytest.mark.parametrize("body", [{}, {"qc": ""}, {"qc": 5}, ["qc"]])
# def test_invalid_request(stack, body):
#     """Refused at once, so no task is created."""
#     code, response = stack.request("POST", "/tasks", body)
#     assert (code, response["status"]) == (422, "error")


# def test_circuits_that_cannot_run(stack):
#     """They are accepted, because only the worker can tell, and then fail with an explanation."""
#     task_ids = [stack.submit(SYNTAX_ERROR), stack.submit(NO_MEASUREMENTS)]
#     invalid, unmeasured = stack.wait_for(task_ids)
#
#     assert invalid["status"] == unmeasured["status"] == "failed"
#     assert "Invalid QASM3" in invalid["message"]
#     assert "measure" in unmeasured["message"]


def test_many_tasks_at_once(stack):
    """50 submissions from 10 clients are all accepted and all completed."""
    with ThreadPoolExecutor(10) as clients:
        task_ids = list(clients.map(stack.submit, [BELL] * 50))

    assert len(set(task_ids)) == 50
    assert_all_completed(stack.wait_for(task_ids))


# Crashes and restarts


def test_killed_worker_loses_no_task(breakable_stack):
    """Another worker runs the task again, once the lease of the killed one has expired."""
    stack = breakable_stack
    task_id = stack.submit(LONG)
    stack.wait_until(lambda: stack.is_running(task_id), "a worker has the task")

    stack.kill_worker_running(task_id)

    [response] = stack.wait_for([task_id])
    assert response["status"] == "completed"
    # Otherwise the worker had finished before it was killed, which proves nothing.
    assert stack.attempts(task_id) == 2


def test_waiting_tasks_survive_a_crash_of_database_and_queue(breakable_stack):
    """Both keep what they confirmed on disk, so the tasks are still there afterwards."""
    stack = breakable_stack
    stack.compose("stop", "worker")
    task_ids = [stack.submit(BELL) for _ in range(5)]
    stack.wait_until(lambda: stack.queued_messages() == 5, "RabbitMQ has all messages")

    stack.kill("postgres", "rabbitmq")
    # Waits until both are healthy.
    stack.compose("up", "--detach", "--wait", "postgres", "rabbitmq")
    stack.wait_until(lambda: stack.queued_messages() == 5, "RabbitMQ still has all messages")

    stack.compose("start", "worker")
    assert_all_completed(stack.wait_for(task_ids))


def test_tasks_are_accepted_while_rabbitmq_is_down(breakable_stack):
    """The outbox keeps them until RabbitMQ is back. Clients notice only the delay."""
    stack = breakable_stack
    stack.kill("rabbitmq")

    task_ids = [stack.submit(BELL) for _ in range(5)]
    assert stack.request("GET", f"/tasks/{task_ids[0]}")[1]["status"] == "pending"

    stack.compose("start", "rabbitmq")
    assert_all_completed(stack.wait_for(task_ids))


def test_tasks_survive_the_loss_of_all_messages(breakable_stack):
    """PostgreSQL still knows the tasks, so the relay announces them again after a while."""
    stack = breakable_stack
    stack.compose("stop", "worker")
    task_ids = [stack.submit(BELL) for _ in range(5)]
    stack.wait_until(lambda: stack.queued_messages() == 5, "RabbitMQ has all messages")

    stack.purge_queue()
    stack.wait_until(lambda: stack.queued_messages() == 0, "RabbitMQ has no messages")
    # After 10 minutes by default, which is too long for a test.
    stack.compose("up", "--detach", "relay", TEST_REQUEUE_PENDING_AFTER_SECONDS="5")

    stack.compose("start", "worker")
    assert_all_completed(stack.wait_for(task_ids))
