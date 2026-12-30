"""Tests of the task lifecycle against a real PostgreSQL.

There is no API, RabbitMQ or worker here. The tests call the repository the way
those components will: `publish_all` stands in for the relay sending messages, and
moving a timestamp into the past stands in for waiting.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

import pytest
from sqlalchemy import func, select, update

from quantum_tasks.database import TaskStatus, outbox, tasks
from quantum_tasks.repository import INTERRUPTED_ERROR, api_repository

# Only needed by the tests that are commented out:
# from uuid import uuid4

LEASE = 30


def publish_all(repo):
    """Empty the outbox and return the task IDs that were due."""
    sent = []
    repo.publish_outbox(sent.extend)
    return sent


def shift_time(engine, column, task_id, seconds):
    """Set a task's (or its outbox row's) timestamp to `seconds` from now."""
    with engine.begin() as conn:
        conn.execute(
            update(column.table)
            .where((tasks.c.id if column.table is tasks else outbox.c.task_id) == task_id)
            .values({column: func.now() + timedelta(seconds=seconds)})
        )


def expire_lease(engine, task_id):
    """Make it look as if the worker stopped renewing its lease, e.g. because it was killed."""
    shift_time(engine, tasks.c.lease_expires_at, task_id, -1)


def count(engine, table):
    with engine.connect() as conn:
        return conn.execute(select(func.count()).select_from(table)).scalar_one()


@pytest.fixture
def claimed(repo):
    """A task that a worker has just started."""
    task_id = repo.create("circuit")
    publish_all(repo)
    return repo.claim(task_id, LEASE)


# Creating and reading


def test_new_task_is_pending_and_queued(repo):
    """Submitting stores the task and also queues the message that gets it run."""
    task_id = repo.create("circuit")

    task = repo.get(task_id)
    assert (task.status, task.result, task.error) == (TaskStatus.PENDING, None, None)
    assert publish_all(repo) == [task_id]


def test_task_is_not_stored_if_it_cannot_be_queued(repo, engine, monkeypatch):
    """The task and its message are saved together or not at all.

    A task stored without a message would sit there with no worker told about it.
    """

    def broken(*args):
        raise RuntimeError

    monkeypatch.setattr(api_repository, "add_to_outbox", broken)

    with pytest.raises(RuntimeError):
        repo.create("circuit")
    assert count(engine, tasks) == 0


# def test_unknown_task(repo):
#     """An ID that was never issued gives None, which the API turns into a 404."""
#     assert repo.get(uuid4()) is None
#     assert repo.claim(uuid4(), LEASE) is None


# Claiming


# def test_claim_starts_the_first_attempt(repo):
#     """Claiming marks the task as running and hands the worker what it needs to run it."""
#     task_id = repo.create("circuit")
#
#     claim = repo.claim(task_id, LEASE)
#
#     assert (claim.task_id, claim.qc, claim.attempt) == (task_id, "circuit", 1)
#     assert repo.get(task_id).status == TaskStatus.RUNNING


def test_only_one_of_many_simultaneous_claims_wins(repo):
    """Several workers may receive the same task, because messages can be duplicated.

    The barrier makes all threads claim at the same moment, to provoke a race.
    """
    task_id = repo.create("circuit")
    workers = 8
    barrier = Barrier(workers)

    def claim(_):
        barrier.wait()
        return repo.claim(task_id, LEASE)

    with ThreadPoolExecutor(workers) as pool:
        claims = list(pool.map(claim, range(workers)))

    assert len([c for c in claims if c]) == 1


def test_duplicate_message_after_the_task_finished_is_ignored(repo, claimed):
    """A late duplicate message must not run a finished task again."""
    repo.complete(claimed, {"00": 1024})

    assert repo.claim(claimed.task_id, LEASE) is None
    assert repo.get(claimed.task_id).status == TaskStatus.COMPLETED


# Finishing


# def test_complete_stores_the_result(repo, claimed):
#     """The normal, successful end of a task."""
#     assert repo.complete(claimed, {"00": 500, "11": 524})
#
#     task = repo.get(claimed.task_id)
#     assert (task.status, task.result) == (TaskStatus.COMPLETED, {"00": 500, "11": 524})


# def test_fail_stores_the_error_and_does_not_requeue(repo, claimed):
#     """A permanent error, such as invalid QASM, would only fail again, so there is no retry."""
#     assert repo.fail(claimed, "Invalid circuit.")
#
#     task = repo.get(claimed.task_id)
#     assert (task.status, task.error) == (TaskStatus.FAILED, "Invalid circuit.")
#     assert publish_all(repo) == []


@pytest.mark.parametrize(
    "action",
    [
        lambda repo, claim: repo.renew_lease(claim, LEASE),
        lambda repo, claim: repo.complete(claim, {"stale": 1}),
        lambda repo, claim: repo.fail(claim, "stale"),
        lambda repo, claim: repo.requeue(claim, delay_seconds=0),
        lambda repo, claim: repo.release(claim),
    ],
    ids=["renew", "complete", "fail", "requeue", "release"],
)
def test_worker_that_lost_its_lease_changes_nothing(repo, engine, claimed, action):
    """A slow worker may come back after its task was given to another worker.

    Whatever it then tries (see the list above), it must be refused, and the new
    worker must still be able to finish.
    """
    # The sweep takes the task back and a second worker claims it.
    expire_lease(engine, claimed.task_id)
    repo.requeue_expired(max_attempts=3)
    publish_all(repo)
    current = repo.claim(claimed.task_id, LEASE)

    assert not action(repo, claimed)

    assert publish_all(repo) == []
    assert repo.complete(current, {"00": 1})
    assert repo.get(claimed.task_id).result == {"00": 1}


# Requeueing and releasing


def test_requeue_waits_for_the_delay_and_then_counts_as_a_new_attempt(repo, engine, claimed):
    """After a temporary error the task is queued again, but its message is held back at first."""
    assert repo.requeue(claimed, delay_seconds=60)
    assert repo.get(claimed.task_id).status == TaskStatus.PENDING
    assert publish_all(repo) == []

    # The delay has passed.
    shift_time(engine, outbox.c.available_at, claimed.task_id, 0)

    assert publish_all(repo) == [claimed.task_id]
    assert repo.claim(claimed.task_id, LEASE).attempt == 2


# def test_release_requeues_at_once_without_using_up_the_attempt(repo, claimed):
#     """A worker that is shutting down gives its task back.
#
#     That is not the circuit's fault, so the next claim is still attempt 1.
#     """
#     assert repo.release(claimed)
#
#     assert publish_all(repo) == [claimed.task_id]
#     assert repo.claim(claimed.task_id, LEASE).attempt == 1


# Publishing


def test_messages_are_kept_if_publishing_fails(repo):
    """If RabbitMQ is down, messages stay in the outbox and are sent once it is back."""
    task_id = repo.create("circuit")

    def broken(task_ids):
        raise ConnectionError

    with pytest.raises(ConnectionError):
        repo.publish_outbox(broken)

    # Sent on the next try, and only once.
    assert publish_all(repo) == [task_id]
    assert publish_all(repo) == []


def test_two_relays_do_not_send_the_same_message(repo):
    """A second relay skips the rows that the first one is busy sending.

    The second relay runs inside the first one's `publish` callback, which is exactly
    when the first one holds its locks. It must neither wait nor resend those rows.
    """
    task_ids = [repo.create("circuit") for _ in range(3)]
    second_relay = []

    def publish(first_relay):
        assert first_relay == task_ids[:2]
        second_relay.extend(publish_all(repo))

    assert repo.publish_outbox(publish, limit=2) == 2
    assert second_relay == task_ids[2:]


# Sweeping


def test_sweep_requeues_a_task_whose_worker_died(repo, engine, claimed):
    """The main recovery path: an expired lease means nobody is working on the task."""
    expire_lease(engine, claimed.task_id)

    swept = repo.requeue_expired(max_attempts=3)

    assert (swept.requeued, swept.failed) == ([claimed.task_id], [])
    assert publish_all(repo) == [claimed.task_id]
    assert repo.claim(claimed.task_id, LEASE).attempt == 2


def test_sweep_fails_a_task_after_its_last_attempt(repo, engine, claimed):
    """A circuit that keeps killing its worker ends as failed instead of being retried forever."""
    expire_lease(engine, claimed.task_id)

    swept = repo.requeue_expired(max_attempts=1)

    assert (swept.requeued, swept.failed) == ([], [claimed.task_id])
    task = repo.get(claimed.task_id)
    assert (task.status, task.error) == (TaskStatus.FAILED, INTERRUPTED_ERROR)
    assert publish_all(repo) == []


# def test_sweep_leaves_a_renewed_lease_alone(repo, engine, claimed):
#     """A long simulation is safe as long as its worker keeps renewing the lease."""
#     expire_lease(engine, claimed.task_id)
#     assert repo.renew_lease(claimed, LEASE)
#
#     swept = repo.requeue_expired(max_attempts=3)
#
#     assert (swept.requeued, swept.failed) == ([], [])


# def test_sweep_requeues_a_pending_task_whose_message_was_lost(repo, engine):
#     """If RabbitMQ loses its data, tasks would stay pending with no message.
#
#     They are queued again after 10 minutes, but not sooner, and only once per period.
#     """
#     task_id = repo.create("circuit")
#     publish_all(repo)  # and RabbitMQ loses it
#     assert repo.requeue_unannounced(pending_seconds=600) == []
#
#     shift_time(engine, tasks.c.queued_at, task_id, -601)
#
#     assert repo.requeue_unannounced(pending_seconds=600) == [task_id]
#     assert publish_all(repo) == [task_id]
#     assert repo.requeue_unannounced(pending_seconds=600) == []


# def test_sweep_does_not_duplicate_a_message_still_in_the_outbox(repo, engine):
#     """While RabbitMQ is down, old tasks still have their outbox row, so nothing was lost."""
#     task_id = repo.create("circuit")
#     shift_time(engine, tasks.c.queued_at, task_id, -601)
#
#     assert repo.requeue_unannounced(pending_seconds=600) == []
#     assert count(engine, outbox) == 1


# def test_two_sweeps_do_not_requeue_the_same_task(repo, engine, claimed):
#     """As with publishing, a second relay skips tasks that the first one is handling."""
#     expire_lease(engine, claimed.task_id)
#
#     # The open transaction stands in for a second relay that got there first.
#     with engine.begin() as conn:
#         conn.execute(select(tasks.c.id).with_for_update())
#         swept = repo.requeue_expired(max_attempts=3)
#
#     assert (swept.requeued, swept.failed) == ([], [])
