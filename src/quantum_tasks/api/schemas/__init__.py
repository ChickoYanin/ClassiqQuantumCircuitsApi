"""Request and response bodies."""

from quantum_tasks.api.schemas.error_response import ErrorResponse
from quantum_tasks.api.schemas.health import Health
from quantum_tasks.api.schemas.task_completed import TaskCompleted
from quantum_tasks.api.schemas.task_failed import TaskFailed
from quantum_tasks.api.schemas.task_pending import TaskPending
from quantum_tasks.api.schemas.task_request import TaskRequest
from quantum_tasks.api.schemas.task_submitted import TaskSubmitted

__all__ = [
    "ErrorResponse",
    "Health",
    "TaskCompleted",
    "TaskFailed",
    "TaskPending",
    "TaskRequest",
    "TaskSubmitted",
]
