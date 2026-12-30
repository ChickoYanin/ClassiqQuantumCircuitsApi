"""RabbitMQ: the connection, the task queue and confirmed publishing.

Every step is logged, whether it works or not. The logs name the server and the
tasks, but never the password.
"""

import logging
from collections.abc import Sequence
from contextlib import suppress
from uuid import UUID

from pika import BasicProperties, Connection, DeliveryMode, URLParameters
from pika.exceptions import ConnectionClosedByClient

from quantum_tasks.messaging.confirms import Confirms

logger = logging.getLogger(__name__)

TASK_QUEUE = "tasks"

_TIMEOUT_SECONDS = 10
_PERSISTENT = BasicProperties(delivery_mode=DeliveryMode.Persistent)


def connect(url: str) -> Connection:
    """Connect, and make sure the task queue exists."""
    parameters = URLParameters(url)
    # RabbitMQ stops accepting messages when it is short of memory or disk.
    # Without this, publishing would then wait forever.
    parameters.blocked_connection_timeout = _TIMEOUT_SECONDS
    server = {"host": parameters.host, "port": parameters.port}

    logger.info("Connecting to RabbitMQ", extra=server)
    try:
        connection = Connection(
            parameters, on_close_callback=_log_disconnect, timeout=_TIMEOUT_SECONDS
        )
    except Exception as error:
        logger.error("Could not connect to RabbitMQ", extra={**server, "reason": repr(error)})
        raise
    logger.info("Connected to RabbitMQ", extra=server)

    try:
        # A quorum queue keeps messages on disk, so they survive a restart.
        queue = connection.channel().queue_declare(
            TASK_QUEUE, durable=True, arguments={"x-queue-type": "quorum"}
        )
    except BaseException as error:
        logger.error(
            "Could not set up the queue", extra={"queue": TASK_QUEUE, "reason": repr(error)}
        )
        connection.close()
        raise
    logger.info(
        "Queue ready", extra={"queue": TASK_QUEUE, "messages_waiting": queue.method.message_count}
    )
    return connection


def publish(connection: Connection, task_ids: Sequence[UUID]) -> None:
    """Send one message per task, and return once RabbitMQ has stored them all."""
    logger.info("Publishing tasks", extra={"queue": TASK_QUEUE, "count": len(task_ids)})
    try:
        _publish_and_confirm(connection, task_ids)
    except Exception as error:
        for task_id in task_ids:
            logger.error(
                "Task not published, will be retried",
                extra={"task_id": task_id, "reason": repr(error)},
            )
        raise
    for task_id in task_ids:
        logger.info("Task published", extra={"task_id": task_id})


def _publish_and_confirm(connection: Connection, task_ids: Sequence[UUID]) -> None:
    confirms = Confirms(len(task_ids))
    # A new channel numbers its messages from 1, so confirmations that arrive
    # late for an earlier, failed batch cannot be mistaken for this one's.
    channel = connection.channel()
    try:
        channel.add_on_return_callback(confirms.on_return)
        channel.confirm_delivery(confirms.on_confirm)
        for task_id in task_ids:
            channel.basic_publish(
                "", TASK_QUEUE, str(task_id).encode(), _PERSISTENT, mandatory=True
            )
        confirms.wait(_TIMEOUT_SECONDS)
    finally:
        # The outcome is already known, so a problem while closing is irrelevant.
        with suppress(Exception):
            channel.close()


def _log_disconnect(_connection: Connection, reason: Exception) -> None:
    if isinstance(reason, ConnectionClosedByClient):
        logger.info("Disconnected from RabbitMQ")
    else:
        logger.warning("Lost the connection to RabbitMQ", extra={"reason": repr(reason)})
