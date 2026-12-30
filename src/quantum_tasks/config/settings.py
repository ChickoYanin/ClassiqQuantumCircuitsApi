"""Settings shared by every component."""

from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Shared by every component, and enough for migrations and utilities."""

    # URLs are secret so that passwords do not appear if settings are logged.
    database_url: SecretStr
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
