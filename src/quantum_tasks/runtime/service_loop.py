"""What the relay and the worker have in common: running until told to stop."""

import logging
import signal
from collections.abc import Callable
from threading import Event

logger = logging.getLogger(__name__)

FIRST_RETRY_SECONDS = 1
MAX_RETRY_SECONDS = 10


def stop_on_signals() -> Event:
    """Return an event that is set when Docker or the user asks the process to stop."""
    stop = Event()
    for signal_number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signal_number, lambda *_: stop.set())
    return stop


def run_until_stopped(
    name: str, work: Callable[[], None], reset: Callable[[], None], stop: Event
) -> None:
    """Call `work` again and again. If it fails, call `reset`, wait and carry on."""
    retry_seconds = FIRST_RETRY_SECONDS
    while not stop.is_set():
        try:
            work()
        except Exception as error:
            # Nothing is lost: the state of every task is in the database.
            # %r, because some of pika's errors have an empty message.
            logger.exception("%s failed, retrying in %s s: %r", name, retry_seconds, error)
            reset()
            stop.wait(retry_seconds)
            retry_seconds = min(retry_seconds * 2, MAX_RETRY_SECONDS)
        else:
            retry_seconds = FIRST_RETRY_SECONDS
    reset()
