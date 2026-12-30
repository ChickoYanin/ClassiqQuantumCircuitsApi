"""What all repositories have in common."""

from sqlalchemy import Engine


class Repository:
    """Each method of a repository runs in its own transaction."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine
