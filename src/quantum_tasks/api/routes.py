"""The task and health endpoints."""

import logging
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import RedirectResponse

from quantum_tasks.api.schemas import (
    ErrorResponse,
    Health,
    TaskCompleted,
    TaskFailed,
    TaskPending,
    TaskRequest,
    TaskSubmitted,
)
from quantum_tasks.database import TaskStatus
from quantum_tasks.repository import ApiRepository

logger = logging.getLogger(__name__)
router = APIRouter()


def get_repository(request: Request) -> ApiRepository:
    return request.app.state.repository


Repository = Annotated[ApiRepository, Depends(get_repository)]


def _errors(*codes: int) -> dict:
    """Describe error responses in the generated API docs."""
    return {code: {"model": ErrorResponse} for code in codes}


# FastAPI runs plain `def` endpoints in a thread pool, so database calls do not
# hold up other requests.


@router.get("/", include_in_schema=False)
async def start_page() -> RedirectResponse:
    """Open the Swagger page, where the API can be tried out."""
    return RedirectResponse("/docs")


@router.post(
    "/tasks",
    tags=["Tasks"],
    summary="Submit a circuit",
    status_code=status.HTTP_202_ACCEPTED,
    responses=_errors(413, 422, 503),
)
def submit_task(body: TaskRequest, repository: Repository) -> TaskSubmitted:
    """Stores the circuit and returns at once. A worker runs it as soon as one is free."""
    task_id = repository.create(body.qc)
    logger.info("Task submitted", extra={"task_id": task_id})
    return TaskSubmitted(task_id=str(task_id))


@router.get(
    "/tasks/{task_id}", tags=["Tasks"], summary="Get a task's result", responses=_errors(404, 503)
)
def get_task(task_id: str, repository: Repository) -> TaskCompleted | TaskPending | TaskFailed:
    """The result counts how often each outcome was measured."""
    # Parsed here, because a malformed ID should be a 404 like any unknown ID.
    try:
        task = repository.get(UUID(task_id))
    except ValueError:
        task = None
    if task is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Task not found.")

    match task.status:
        case TaskStatus.COMPLETED:
            return TaskCompleted(result=task.result)
        case TaskStatus.FAILED:
            return TaskFailed(message=task.error)
        case _:
            return TaskPending()


@router.get("/health/live", tags=["Health"])
async def live() -> Health:
    """The process is up. Async, so it answers even if all threads are busy."""
    return Health()


@router.get("/health/ready", tags=["Health"], responses=_errors(503))
def ready(repository: Repository) -> Health:
    """The database is reachable, so requests can be served."""
    repository.ping()
    return Health()
