"""Builds the FastAPI application."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from quantum_tasks.api.errors import add_error_handlers
from quantum_tasks.api.routes import router
from quantum_tasks.api.size_limit import RequestSizeLimit
from quantum_tasks.config import ApiSettings
from quantum_tasks.database import create_db_engine
from quantum_tasks.repository import ApiRepository

# Shown at the top of the Swagger page.
DESCRIPTION = """
Runs quantum circuits in the background.

1. Submit a circuit with **POST /tasks** and copy the `task_id` from the response.
2. Fetch its result with **GET /tasks/{task_id}**. Repeat this while the status is `pending`.
"""


def create_app(settings: ApiSettings) -> FastAPI:
    engine = create_db_engine(settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        engine.dispose()

    app = FastAPI(
        title="Quantum circuit tasks",
        description=DESCRIPTION,
        lifespan=lifespan,
        # Fields can be filled in at once, without a click on "Try it out" first.
        swagger_ui_parameters={"tryItOutEnabled": True},
    )
    app.state.repository = ApiRepository(engine)
    app.include_router(router)
    app.add_middleware(RequestSizeLimit, max_bytes=settings.max_request_bytes)
    add_error_handlers(app)
    return app
