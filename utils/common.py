"""What the scripts have in common."""

import sys
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy.exc import OperationalError

from quantum_tasks.config import Settings
from quantum_tasks.database import create_db_engine
from quantum_tasks.repository import AdminRepository


@contextmanager
def open_repository() -> Iterator[AdminRepository]:
    """Connect to the database in DATABASE_URL."""
    engine = create_db_engine(Settings(), limit_queries=False)
    try:
        yield AdminRepository(engine)
    except OperationalError as error:
        sys.exit(f"Database error: {error.orig}")
    finally:
        engine.dispose()


def confirm(question: str) -> bool:
    """Ask on the terminal. Anything but "y" or "yes" means no, and so does no terminal."""
    try:
        answer = input(f"{question} [y/N] ")
    except EOFError:
        print()
        return False
    return answer.strip().lower() in ("y", "yes")
