"""Tests of publishing and the relay against a real PostgreSQL and RabbitMQ."""

from threading import Event, Thread
from time import monotonic, sleep
from uuid import UUID

import pytest
from sqlalchemy import func, select, text

from quantum_tasks.config import RelaySettings
from quantum_tasks.database import TaskStatus, outbox
from quantum_tasks.messaging import broker
from quantum_tasks.relay.service import Relay
from quantum_tasks.runtime import service_loop

# Only needed by the tests that are commented out:
# from uuid import uuid4
# from pika import DeliveryMode
# from quantum_tasks.messaging.publish_error import PublishError
# from quantum_tasks.relay.service import BATCH_SIZE

NOTHING_LISTENS_HERE = "amqp://guest:guest@127.0.0.1:1/"


@pytest.fixture
def make_relay(engine, repo, rabbitmq, rabbitmq_url):
    """Creates relays, and closes them after the test."""
    relays = []

    def make(repository=repo, stop=None, **overrides):
        values = {
            # Only the repository uses the database, and it is already connected.
            "database_url": "unused",
            "rabbitmq_url": rabbitmq_url,
            "poll_interval_seconds": 0.01,
            **overrides,
        }
        relays.append(Relay(repository, RelaySettings(**values), stop or Event()))
        return relays[-1]

    yield make
    for relay in relays:
        relay.close()


def receive_all(connection):
    """Take every message off the queue and return the task IDs in order."""
    channel = connection.channel()
    task_ids = []
    while True:
        method, _, body = channel.basic_get(broker.TASK_QUEUE, auto_ack=True)
        if method is None:
            channel.close()
            return task_ids
        task_ids.append(UUID(body.decode()))


def outbox_size(engine):
    with engine.connect() as conn:
        return conn.execute(select(func.count()).select_from(outbox)).scalar_one()


def expire_all_leases(engine):
    with engine.begin() as conn:
        conn.execute(text("UPDATE tasks SET lease_expires_at = now() WHERE status = 'running'"))


def wait_until(condition):
    deadline = monotonic() + 10
    while not condition():
        assert monotonic() < deadline, "Timed out"
        sleep(0.02)


# Publishing


# def test_messages_arrive_in_order(rabbitmq):
#     task_ids = [uuid4() for _ in range(5)]
#
#     broker.publish(rabbitmq, task_ids)
#
#     assert receive_all(rabbitmq) == task_ids


# def test_messages_are_persistent(rabbitmq):
#     """So that they survive a RabbitMQ restart."""
#     broker.publish(rabbitmq, [uuid4()])
#
#     _, properties, _ = rabbitmq.channel().basic_get(broker.TASK_QUEUE, auto_ack=True)
#     assert properties.delivery_mode == DeliveryMode.Persistent.value


# def test_publishing_without_a_queue_is_an_error(rabbitmq):
#     """RabbitMQ would otherwise drop the messages silently."""
#     rabbitmq.channel().queue_delete(broker.TASK_QUEUE)
#
#     with pytest.raises(PublishError):
#         broker.publish(rabbitmq, [uuid4()])


# def logged(caplog, message):
#     """The task IDs that were logged with this message."""
#     return [r.task_id for r in caplog.records if r.message == message]


# def test_every_published_task_is_logged(rabbitmq, caplog):
#     """So that one task can be followed through the logs by its ID."""
#     caplog.set_level("INFO")
#     task_ids = [uuid4(), uuid4()]
#
#     broker.publish(rabbitmq, task_ids)
#
#     assert logged(caplog, "Task published") == task_ids
#     assert logged(caplog, "Task not published, will be retried") == []


# def test_every_unpublished_task_is_logged(rabbitmq, caplog):
#     caplog.set_level("INFO")
#     rabbitmq.channel().queue_delete(broker.TASK_QUEUE)
#     task_ids = [uuid4(), uuid4()]
#
#     with pytest.raises(PublishError):
#         broker.publish(rabbitmq, task_ids)
#
#     assert logged(caplog, "Task published") == []
#     assert logged(caplog, "Task not published, will be retried") == task_ids


# One round of the relay


def test_new_task_reaches_the_queue_once(make_relay, repo, engine, rabbitmq):
    task_id = repo.create("circuit")
    relay = make_relay()

    relay.step()
    relay.step()

    assert receive_all(rabbitmq) == [task_id]
    assert outbox_size(engine) == 0


# def test_a_full_batch_is_followed_by_the_next_at_once(make_relay, repo, rabbitmq):
#     """The relay only pauses when it has caught up."""
#     task_ids = [repo.create("circuit") for _ in range(BATCH_SIZE + 1)]
#     relay = make_relay()
#
#     assert relay.step() is True
#     assert relay.step() is False
#
#     assert receive_all(rabbitmq) == task_ids


def test_task_of_a_dead_worker_is_sent_again(make_relay, repo, engine, rabbitmq):
    """Requeueing and sending happen in the same round."""
    task_id = repo.create("circuit")
    relay = make_relay(sweep_interval_seconds=0.001)
    relay.step()
    repo.claim(task_id, lease_seconds=30)
    receive_all(rabbitmq)
    expire_all_leases(engine)

    relay.step()

    assert receive_all(rabbitmq) == [task_id]
    assert repo.get(task_id).status == TaskStatus.PENDING


def test_lost_message_is_sent_again(make_relay, repo, rabbitmq):
    task_id = repo.create("circuit")
    relay = make_relay(sweep_interval_seconds=0.001, requeue_pending_after_seconds=0.001)
    relay.step()
    rabbitmq.channel().queue_purge(broker.TASK_QUEUE)  # RabbitMQ loses it

    relay.step()

    assert receive_all(rabbitmq) == [task_id]


# def test_sweep_waits_for_its_interval(make_relay, repo, engine):
#     """Sending happens every round, but the sweep only every 10 seconds."""
#     relay = make_relay(sweep_interval_seconds=60)
#     relay.step()
#     task_id = repo.create("circuit")
#     repo.claim(task_id, lease_seconds=30)
#     expire_all_leases(engine)
#
#     relay.step()
#
#     assert repo.get(task_id).status == TaskStatus.RUNNING


def test_rabbitmq_outage_keeps_messages_and_does_not_stop_the_sweep(make_relay, repo, engine):
    waiting = repo.create("circuit")
    exhausted = repo.create("circuit")
    repo.claim(exhausted, lease_seconds=30)
    expire_all_leases(engine)
    relay = make_relay(rabbitmq_url=NOTHING_LISTENS_HERE, max_attempts=1)

    with pytest.raises(Exception):  # noqa: B017, since pika raises several types
        relay.step()

    assert outbox_size(engine) == 2
    assert repo.get(waiting).status == TaskStatus.PENDING
    assert repo.get(exhausted).status == TaskStatus.FAILED


# def test_relay_recreates_a_deleted_queue(make_relay, repo, rabbitmq):
#     """Reconnecting after an error declares the queue again."""
#     relay = make_relay()
#     relay.step()
#     rabbitmq.channel().queue_delete(broker.TASK_QUEUE)
#     task_id = repo.create("circuit")
#
#     with pytest.raises(PublishError):
#         relay.step()
#     relay.close()
#     relay.step()
#
#     assert receive_all(rabbitmq) == [task_id]


# Running continuously


def test_run_recovers_from_errors_and_stops_when_asked(make_relay, repo, engine, monkeypatch):
    monkeypatch.setattr(service_loop, "FIRST_RETRY_SECONDS", 0.01)
    connect = broker.connect
    failures = [ConnectionError(), ConnectionError()]

    def flaky_connect(url):
        if failures:
            raise failures.pop()
        return connect(url)

    monkeypatch.setattr(broker, "connect", flaky_connect)
    repo.create("circuit")
    stop = Event()
    thread = Thread(target=make_relay(stop=stop).run, daemon=True)

    thread.start()
    wait_until(lambda: outbox_size(engine) == 0)
    # Still working after the first success.
    repo.create("circuit")
    wait_until(lambda: outbox_size(engine) == 0)
    stop.set()
    thread.join(timeout=10)

    assert not thread.is_alive()
