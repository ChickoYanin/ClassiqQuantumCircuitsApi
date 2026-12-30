"""Building blocks that the repositories share.

Two rules keep tasks from being lost or overwritten:

* Whatever makes a task pending also adds its outbox row, in the same transaction.
* A worker can only change a task while it holds the task's current lease token.

All times come from the database clock, so clock differences between containers
do not matter.
"""

from collections.abc import Sequence
from datetime import timedelta
from uuid import UUID

from sqlalchemy import Connection, func, insert, select

from quantum_tasks.database import TaskStatus, outbox, tasks
from quantum_tasks.repository.task import Task


def find_task(conn: Connection, task_id: UUID) -> Task | None:
    query = select(tasks.c.id, tasks.c.status, tasks.c.result, tasks.c.error).where(
        tasks.c.id == task_id
    )
    row = conn.execute(query).one_or_none()
    return None if row is None else Task(row.id, TaskStatus(row.status), row.result, row.error)


def from_now(seconds: float):
    return func.now() + timedelta(seconds=seconds)


def pending() -> dict:
    return {
        "status": TaskStatus.PENDING,
        "queued_at": func.now(),
        "lease_token": None,
        "lease_expires_at": None,
    }


def finished(status: TaskStatus, **outcome) -> dict:
    return {
        "status": status,
        "finished_at": func.now(),
        "lease_token": None,
        "lease_expires_at": None,
        **outcome,
    }


def add_to_outbox(conn: Connection, task_ids: Sequence[UUID], delay_seconds: float = 0) -> None:
    available_at = from_now(delay_seconds)
    conn.execute(
        insert(outbox).values([{"task_id": id_, "available_at": available_at} for id_ in task_ids])
    )
