"""What the API does with tasks."""

from uuid import UUID

from sqlalchemy import insert, select

from quantum_tasks.database import tasks
from quantum_tasks.repository.repository import Repository
from quantum_tasks.repository.statements import add_to_outbox, find_task
from quantum_tasks.repository.task import Task


class ApiRepository(Repository):
    def ping(self) -> None:
        """Raise an error if the database cannot be reached."""
        with self._engine.connect() as conn:
            conn.execute(select(1))

    def create(self, qc: str) -> UUID:
        with self._engine.begin() as conn:
            task_id = conn.execute(insert(tasks).values(qc=qc).returning(tasks.c.id)).scalar_one()
            add_to_outbox(conn, [task_id])
        return task_id

    def get(self, task_id: UUID) -> Task | None:
        with self._engine.connect() as conn:
            return find_task(conn, task_id)
