"""Settings of the API."""

from pydantic import Field

from quantum_tasks.config.settings import Settings


class ApiSettings(Settings):
    max_request_bytes: int = Field(default=1_000_000, gt=0)
