"""What the relay does with tasks and the outbox."""

from collections.abc import Callable
from uuid import UUID

from sqlalchemy import delete, exists, func, select, update

from quantum_tasks.database import TaskStatus, outbox, tasks
from quantum_tasks.repository.repository import Repository
from quantum_tasks.repository.statements import add_to_outbox, finished, from_now, pending
from quantum_tasks.repository.sweep_result import SweepResult

INTERRUPTED_ERROR = "Execution was interrupted too many times."


class RelayRepository(Repository):
    """Rows locked by another relay are skipped, so running more than one is safe."""

    def publish_outbox(self, publish: Callable[[list[UUID]], None], limit: int = 100) -> int:
        """Pass due task IDs to `publish`, and forget them once it returns.

        If `publish` raises, every row is kept and will be sent again.
        """
        due = (
            select(outbox.c.id, outbox.c.task_id)
            .where(outbox.c.available_at <= func.now())
            .order_by(outbox.c.available_at, outbox.c.id)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        with self._engine.begin() as conn:
            rows = conn.execute(due).all()
            if rows:
                publish([row.task_id for row in rows])
                conn.execute(delete(outbox).where(outbox.c.id.in_([row.id for row in rows])))
        return len(rows)

    def requeue_expired(self, max_attempts: int, limit: int = 100) -> SweepResult:
        """Requeue tasks whose worker stopped renewing, or fail them after the last attempt."""
        expired = (
            select(tasks.c.id, tasks.c.attempts)
            .where(tasks.c.status == TaskStatus.RUNNING, tasks.c.lease_expires_at <= func.now())
            .order_by(tasks.c.lease_expires_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        with self._engine.begin() as conn:
            rows = conn.execute(expired).all()
            requeued = [row.id for row in rows if row.attempts < max_attempts]
            failed = [row.id for row in rows if row.attempts >= max_attempts]
            if requeued:
                conn.execute(update(tasks).where(tasks.c.id.in_(requeued)).values(pending()))
                add_to_outbox(conn, requeued)
            if failed:
                values = finished(TaskStatus.FAILED, error=INTERRUPTED_ERROR)
                conn.execute(update(tasks).where(tasks.c.id.in_(failed)).values(values))
        return SweepResult(requeued, failed)

    def requeue_unannounced(self, pending_seconds: float, limit: int = 100) -> list[UUID]:
        """Queue tasks again that have been pending for long, in case RabbitMQ lost them.

        This may duplicate a message that is still waiting, which `claim` tolerates.
        """
        stale = (
            select(tasks.c.id)
            .where(
                tasks.c.status == TaskStatus.PENDING,
                tasks.c.queued_at <= from_now(-pending_seconds),
                ~exists().where(outbox.c.task_id == tasks.c.id),
            )
            .order_by(tasks.c.queued_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        with self._engine.begin() as conn:
            task_ids = list(conn.execute(stale).scalars())
            if task_ids:
                conn.execute(update(tasks).where(tasks.c.id.in_(task_ids)).values(pending()))
                add_to_outbox(conn, task_ids)
        return task_ids
