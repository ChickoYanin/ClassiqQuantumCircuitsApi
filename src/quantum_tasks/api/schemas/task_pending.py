"""The answer for a task that is queued or running."""

from typing import Literal

from pydantic import BaseModel


class TaskPending(BaseModel):
    status: Literal["pending"] = "pending"
    message: str = "Task is still in progress."
