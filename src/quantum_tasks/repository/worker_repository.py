"""What a worker does with tasks."""

from uuid import UUID, uuid4

from sqlalchemy import Connection, func, update

from quantum_tasks.database import TaskStatus, tasks
from quantum_tasks.repository.claim import Claim
from quantum_tasks.repository.repository import Repository
from quantum_tasks.repository.statements import add_to_outbox, finished, from_now, pending


class WorkerRepository(Repository):
    """Methods that take a claim report whether it was still valid.

    If not, another attempt owns the task and nothing was changed.
    """

    def claim(self, task_id: UUID, lease_seconds: float) -> Claim | None:
        """Start an attempt, or return None if the task is not pending."""
        token = uuid4()
        statement = (
            update(tasks)
            .where(tasks.c.id == task_id, tasks.c.status == TaskStatus.PENDING)
            .values(
                status=TaskStatus.RUNNING,
                attempts=tasks.c.attempts + 1,
                lease_token=token,
                lease_expires_at=from_now(lease_seconds),
                started_at=func.coalesce(tasks.c.started_at, func.now()),
            )
            .returning(tasks.c.qc, tasks.c.attempts)
        )
        with self._engine.begin() as conn:
            row = conn.execute(statement).one_or_none()
        return None if row is None else Claim(task_id, row.qc, row.attempts, token)

    def renew_lease(self, claim: Claim, lease_seconds: float) -> bool:
        with self._engine.begin() as conn:
            return _update_claimed(conn, claim, lease_expires_at=from_now(lease_seconds))

    def complete(self, claim: Claim, result: dict[str, int]) -> bool:
        with self._engine.begin() as conn:
            return _update_claimed(conn, claim, **finished(TaskStatus.COMPLETED, result=result))

    def fail(self, claim: Claim, error: str) -> bool:
        with self._engine.begin() as conn:
            return _update_claimed(conn, claim, **finished(TaskStatus.FAILED, error=error))

    def requeue(self, claim: Claim, delay_seconds: float) -> bool:
        """Queue the task for another attempt, after a delay."""
        with self._engine.begin() as conn:
            if not _update_claimed(conn, claim, **pending()):
                return False
            add_to_outbox(conn, [claim.task_id], delay_seconds)
        return True

    def release(self, claim: Claim) -> bool:
        """Requeue at once without using up the attempt, for a worker shutting down."""
        with self._engine.begin() as conn:
            if not _update_claimed(conn, claim, **pending(), attempts=tasks.c.attempts - 1):
                return False
            add_to_outbox(conn, [claim.task_id])
        return True


def _update_claimed(conn: Connection, claim: Claim, **values) -> bool:
    statement = (
        update(tasks)
        .where(tasks.c.id == claim.task_id, tasks.c.lease_token == claim.lease_token)
        .values(**values)
    )
    return conn.execute(statement).rowcount == 1
