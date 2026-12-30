"""A task as shown to a developer."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from quantum_tasks.database import TaskStatus


@dataclass(frozen=True)
class TaskSummary:
    """Leaves out the circuit and the result, which can be large."""

    id: UUID
    status: TaskStatus
    attempts: int
    created_at: datetime
    finished_at: datetime | None
    error: str | None
