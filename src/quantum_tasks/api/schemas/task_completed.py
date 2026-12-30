"""The answer for a task that has a result."""

from typing import Literal

from pydantic import BaseModel, Field


class TaskCompleted(BaseModel):
    status: Literal["completed"] = "completed"
    result: dict[str, int] = Field(examples=[{"00": 510, "11": 514}])
