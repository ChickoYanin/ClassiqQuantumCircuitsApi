"""Gives every error the same body: {"status": "error", "message": "..."}."""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from starlette.exceptions import HTTPException as StarletteHTTPException

from quantum_tasks.api.schemas import ErrorResponse

logger = logging.getLogger(__name__)


def add_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(StarletteHTTPException, _http_error)
    app.add_exception_handler(RequestValidationError, _invalid_request)
    for error in (OperationalError, InterfaceError, PoolTimeoutError):
        app.add_exception_handler(error, _database_unavailable)
    app.add_exception_handler(Exception, _unexpected_error)


def _response(status_code: int, message: str, headers=None) -> JSONResponse:
    return JSONResponse(ErrorResponse(message=message).model_dump(), status_code, headers)


async def _http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
    return _response(exc.status_code, exc.detail, exc.headers)


async def _invalid_request(_: Request, exc: RequestValidationError) -> JSONResponse:
    error = exc.errors()[0]
    # The location is ("body", <field>), or something less useful if the body
    # as a whole is wrong.
    field = "qc: " if tuple(error["loc"]) == ("body", "qc") else "Invalid request body: "
    return _response(422, f"{field}{error['msg']}.")


async def _database_unavailable(_: Request, exc: Exception) -> JSONResponse:
    logger.error("Database unavailable", exc_info=exc)
    return _response(503, "Service temporarily unavailable. Please try again later.")


async def _unexpected_error(_: Request, exc: Exception) -> JSONResponse:
    # The server logs the traceback.
    return _response(500, "Internal server error.")
