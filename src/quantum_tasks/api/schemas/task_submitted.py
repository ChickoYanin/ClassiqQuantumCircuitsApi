"""The answer to an accepted POST /tasks."""

from pydantic import BaseModel


class TaskSubmitted(BaseModel):
    task_id: str
    message: str = "Task submitted successfully."
