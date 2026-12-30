"""Tests of the worker against a real PostgreSQL, RabbitMQ and simulator."""

from threading import Event, Thread
from time import monotonic, sleep
from uuid import uuid4

import pytest
from circuits import BELL, ENDLESS, SYNTAX_ERROR
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError

from quantum_tasks.config import WorkerSettings
from quantum_tasks.database import TaskStatus, tasks
from quantum_tasks.messaging import broker
from quantum_tasks.worker import service
from quantum_tasks.worker.execution_crash import ExecutionCrash
from quantum_tasks.worker.service import CRASH_ERROR, Worker


@pytest.fixture
def make_worker(repo, rabbitmq, rabbitmq_url):
    """Creates workers, and closes them after the test."""
    workers = []

    def make(stop=None, **overrides):
        values = {"database_url": "unused", "rabbitmq_url": rabbitmq_url, **overrides}
        workers.append(Worker(repo, WorkerSettings(**values), stop or Event()))
        return workers[-1]

    yield make
    for worker in workers:
        worker.close()


@pytest.fixture
def submit(repo, rabbitmq):
    """Creates a task and sends its message, as the API and relay would."""

    def submit(qc):
        task_id = repo.create(qc)
        repo.publish_outbox(lambda task_ids: broker.publish(rabbitmq, task_ids))
        return task_id

    return submit


def messages_left(worker, rabbitmq):
    """How many messages the worker did not acknowledge."""
    worker.close()
    return rabbitmq.channel().queue_declare(broker.TASK_QUEUE, passive=True).method.message_count


def wait_until(condition):
    deadline = monotonic() + 30
    while not condition():
        assert monotonic() < deadline, "Timed out"
        sleep(0.05)


def start_step(worker):
    thread = Thread(target=worker.step, daemon=True)
    thread.start()
    return thread


def test_circuit_is_run_and_its_result_saved(make_worker, submit, repo, rabbitmq, caplog):
    caplog.set_level("INFO")
    task_id = submit(BELL)
    worker = make_worker()

    worker.step()

    task = repo.get(task_id)
    assert task.status == TaskStatus.COMPLETED
    assert set(task.result) == {"00", "11"}
    assert sum(task.result.values()) == 1024
    assert messages_left(worker, rabbitmq) == 0
    # The story of the task can be followed by its ID.
    story = [r.message for r in caplog.records if getattr(r, "task_id", None) == task_id]
    assert story == ["Task published", "Task claimed", "Task completed"]


def test_faulty_circuit_fails_at_once(make_worker, submit, repo, engine, caplog):
    """The client sees the details, and the logs do not."""
    caplog.set_level("INFO")
    task_id = submit(SYNTAX_ERROR)

    make_worker().step()

    task = repo.get(task_id)
    assert task.status == TaskStatus.FAILED
    assert task.error.startswith("Invalid QASM3: line 4:5")
    assert "Task failed: Invalid QASM3" in caplog.messages
    assert "hq[0" not in caplog.text


def test_time_limit(make_worker, submit, repo):
    """A circuit may loop forever, and would do so again, so there is no retry."""
    task_id = submit(ENDLESS)

    make_worker(execution_timeout_seconds=1).step()

    task = repo.get(task_id)
    assert task.status == TaskStatus.FAILED
    assert task.error == "The circuit ran longer than the limit of 1 seconds."


def test_crash_is_retried_until_the_last_attempt(make_worker, submit, repo, monkeypatch, caplog):
    caplog.set_level("INFO")

    def crash(*_):
        raise ExecutionCrash("Process died with exit code -9")

    monkeypatch.setattr(service, "CircuitProcess", crash)
    task_id = submit(BELL)
    worker = make_worker(max_attempts=2, retry_delay_seconds=0)

    worker.step()
    assert repo.get(task_id).status == TaskStatus.PENDING

    repo.publish_outbox(lambda ids: broker.publish(worker._consumer._connection, ids))
    worker.step()
    task = repo.get(task_id)
    assert (task.status, task.error) == (TaskStatus.FAILED, CRASH_ERROR)
    story = [r.message for r in caplog.records if getattr(r, "task_id", None) == task_id]
    assert story == [
        "Task published",
        "Task claimed",
        "Execution crashed",
        "Task will be retried",
        "Task published",
        "Task claimed",
        "Execution crashed",
        "Task failed: it crashed on its last attempt",
    ]


# def test_messages_that_need_no_work_are_removed(make_worker, repo, rabbitmq):
#     """Duplicates, deleted tasks, and messages that did not come from the relay."""
#     running = repo.create(BELL)
#     claim = repo.claim(running, lease_seconds=30)
#     broker.publish(rabbitmq, [running, uuid4()])
#     rabbitmq.channel().basic_publish("", broker.TASK_QUEUE, b"\xff not a task ID")
#     worker = make_worker()
#
#     for _ in range(3):
#         worker.step()
#
#     assert messages_left(worker, rabbitmq) == 0
#     # The attempt that was already running is not disturbed.
#     assert repo.complete(claim, {"00": 1})


def test_lease_is_renewed_during_a_long_circuit(make_worker, submit, repo, caplog):
    """Otherwise the sweep would give the task to a second worker."""
    submit(ENDLESS)
    worker = make_worker(lease_seconds=1, heartbeat_seconds=0.3, execution_timeout_seconds=3)
    thread = start_step(worker)

    while thread.is_alive():
        swept = repo.requeue_expired(max_attempts=3)
        assert (swept.requeued, swept.failed) == ([], [])
        sleep(0.05)

    assert "Task failed: The circuit ran longer" in caplog.text


def test_worker_gives_up_when_its_lease_was_lost(make_worker, submit, repo, engine, caplog):
    """Another worker owns the task now, so this one must stop and save nothing."""
    task_id = submit(ENDLESS)
    thread = start_step(make_worker(lease_seconds=1, heartbeat_seconds=0.2))
    wait_until(lambda: repo.get(task_id).status == TaskStatus.RUNNING)

    new_owner = uuid4()
    with engine.begin() as conn:
        conn.execute(text("UPDATE tasks SET lease_token = :token"), {"token": new_owner})
    thread.join(timeout=20)

    assert not thread.is_alive()
    assert "Task given up: its lease was lost" in caplog.messages
    with engine.connect() as conn:
        assert conn.execute(select(tasks.c.lease_token)).scalar_one() == new_owner


# def test_stopping_worker_finishes_a_short_task(make_worker, submit, repo):
#     stop = Event()
#     stop.set()
#     task_id = submit(BELL)
#
#     make_worker(stop).step()
#
#     assert repo.get(task_id).status == TaskStatus.COMPLETED


def test_stopping_worker_gives_back_a_long_task(make_worker, submit, repo):
    """It is queued again at once, and the attempt does not count."""
    stop = Event()
    stop.set()
    task_id = submit(ENDLESS)

    make_worker(stop, shutdown_grace_seconds=0.5).step()

    requeued = []
    repo.publish_outbox(requeued.extend)
    assert requeued == [task_id]
    assert repo.claim(task_id, lease_seconds=30).attempt == 1


# def test_result_survives_a_short_database_outage(make_worker, submit, repo, monkeypatch):
#     """Without the retries, a long simulation would have to be repeated."""
#     monkeypatch.setattr(service, "SAVE_RETRY_SECONDS", (0, 0))
#     complete = repo.complete
#     outages = [OperationalError("", {}, Exception()), OperationalError("", {}, Exception())]
#
#     def flaky_complete(claim, result):
#         if outages:
#             raise outages.pop()
#         return complete(claim, result)
#
#     monkeypatch.setattr(repo, "complete", flaky_complete)
#     task_id = submit(BELL)
#
#     make_worker().step()
#
#     assert repo.get(task_id).status == TaskStatus.COMPLETED


def database_down(*_):
    raise OperationalError("", {}, Exception())


def test_message_is_kept_during_a_database_outage(make_worker, submit, repo, monkeypatch):
    """RabbitMQ deletes a message that was returned to it 20 times, so it is not returned."""
    monkeypatch.setattr(service, "FIRST_RETRY_SECONDS", 0)
    claim = repo.claim
    outages = 25

    def flaky_claim(*args):
        nonlocal outages
        if outages:
            outages -= 1
            database_down()
        return claim(*args)

    monkeypatch.setattr(repo, "claim", flaky_claim)
    task_id = submit(BELL)

    # All in one step, so the connection to RabbitMQ stays open.
    make_worker().step()

    assert outages == 0
    assert repo.get(task_id).status == TaskStatus.COMPLETED


# def test_worker_can_stop_during_a_database_outage(
#     make_worker, submit, repo, rabbitmq, monkeypatch
# ):
#     """The message goes back to the queue for another worker."""
#     monkeypatch.setattr(repo, "claim", database_down)
#     submit(BELL)
#     stop = Event()
#     stop.set()
#     worker = make_worker(stop)
#
#     with pytest.raises(OperationalError):
#         worker.step()
#
#     assert messages_left(worker, rabbitmq) == 1


# def test_worker_notices_that_its_queue_was_deleted(make_worker, rabbitmq):
#     """The connection stays open in this case, so the worker would wait forever."""
#     worker = make_worker()
#     worker.step()
#
#     rabbitmq.channel().queue_delete(broker.TASK_QUEUE)
#
#     with pytest.raises(ConnectionError):
#         for _ in range(10):
#             worker.step()
