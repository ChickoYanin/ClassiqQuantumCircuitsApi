"""What the developer scripts do with tasks."""

from uuid import UUID

from sqlalchemy import delete, func, select, update

from quantum_tasks.database import TaskStatus, outbox, tasks
from quantum_tasks.repository.repository import Repository
from quantum_tasks.repository.statements import add_to_outbox, find_task, finished, pending
from quantum_tasks.repository.task import Task
from quantum_tasks.repository.task_summary import TaskSummary


class AdminRepository(Repository):
    """These changes need no claim. A worker that is running the task loses its
    lease, so it can no longer save a result.
    """

    def get(self, task_id: UUID) -> Task | None:
        with self._engine.connect() as conn:
            return find_task(conn, task_id)

    def count_by_status(self) -> dict[TaskStatus, int]:
        query = select(tasks.c.status, func.count()).group_by(tasks.c.status)
        with self._engine.connect() as conn:
            counts = {status: count for status, count in conn.execute(query)}
        return {status: counts.get(status, 0) for status in TaskStatus}

    def list_recent(self, limit: int, status: TaskStatus | None = None) -> list[TaskSummary]:
        """The newest tasks first."""
        query = (
            select(
                tasks.c.id,
                tasks.c.status,
                tasks.c.attempts,
                tasks.c.created_at,
                tasks.c.finished_at,
                tasks.c.error,
            )
            .order_by(tasks.c.created_at.desc())
            .limit(limit)
        )
        if status is not None:
            query = query.where(tasks.c.status == status)
        with self._engine.connect() as conn:
            rows = conn.execute(query).all()
        return [TaskSummary(row.id, TaskStatus(row.status), *row[2:]) for row in rows]

    def delete_all(self, status: TaskStatus | None = None) -> int:
        """Delete every task, or those with one status. Their outbox rows go with them."""
        statement = delete(tasks)
        if status is not None:
            statement = statement.where(tasks.c.status == status)
        with self._engine.begin() as conn:
            return conn.execute(statement).rowcount

    def force_requeue(self, task_id: UUID, expected: TaskStatus) -> bool:
        """Start a task over, unless its status is no longer the expected one."""
        statement = (
            update(tasks)
            .where(tasks.c.id == task_id, tasks.c.status == expected)
            .values(
                **pending(), attempts=0, result=None, error=None, started_at=None, finished_at=None
            )
        )
        with self._engine.begin() as conn:
            if conn.execute(statement).rowcount == 0:
                return False
            # Also replaces a delayed retry, so that the task runs now.
            conn.execute(delete(outbox).where(outbox.c.task_id == task_id))
            add_to_outbox(conn, [task_id])
        return True

    def force_fail(self, task_id: UUID, error: str) -> bool:
        """Fail a task that has not finished yet."""
        unfinished = (TaskStatus.PENDING, TaskStatus.RUNNING)
        statement = (
            update(tasks)
            .where(tasks.c.id == task_id, tasks.c.status.in_(unfinished))
            .values(finished(TaskStatus.FAILED, error=error))
        )
        with self._engine.begin() as conn:
            if conn.execute(statement).rowcount == 0:
                return False
            conn.execute(delete(outbox).where(outbox.c.task_id == task_id))
        return True
