"""The answer for a task that could not be run."""

from typing import Literal

from pydantic import BaseModel


class TaskFailed(BaseModel):
    status: Literal["failed"] = "failed"
    message: str
