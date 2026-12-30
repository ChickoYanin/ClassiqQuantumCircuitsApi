"""A task as the API sees it."""

from dataclasses import dataclass
from uuid import UUID

from quantum_tasks.database import TaskStatus


@dataclass(frozen=True)
class Task:
    id: UUID
    status: TaskStatus
    result: dict[str, int] | None
    error: str | None
