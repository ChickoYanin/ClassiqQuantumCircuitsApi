"""JSON logging to stdout, one object per line."""

import logging
import sys

from quantum_tasks.runtime.json_formatter import JsonFormatter


def setup_logging(level: str) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=level, handlers=[handler], force=True)
    # pika reports each failed connection about six times. The code that connects
    # logs the failure itself, so only pika's other warnings are of interest.
    logging.getLogger("pika").setLevel(logging.WARNING)
    for name in ("pika.adapters.utils", "pika.adapters.base_connection"):
        logging.getLogger(name).setLevel(logging.CRITICAL)
