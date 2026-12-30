"""Receives messages from the task queue."""

import logging
from contextlib import suppress
from queue import Empty, Queue
from threading import Event

from quantum_tasks.messaging import broker
from quantum_tasks.worker.delivery import Delivery

logger = logging.getLogger(__name__)


class TaskConsumer:
    """pika delivers messages on a thread of its own; `receive` hands them to the caller's."""

    def __init__(self, rabbitmq_url: str) -> None:
        self._inbox: Queue[Delivery] = Queue()
        self._cancelled = Event()
        self._connection = broker.connect(rabbitmq_url)
        try:
            self._channel = self._connection.channel()
            # One message at a time, so that waiting tasks go to whichever worker is free.
            self._channel.basic_qos(prefetch_count=1)
            self._channel.add_on_cancel_callback(lambda _: self._cancelled.set())
            self._channel.basic_consume(broker.TASK_QUEUE, self._on_message)
        except BaseException:
            self.close()
            raise
        logger.info("Waiting for tasks", extra={"queue": broker.TASK_QUEUE})

    def receive(self, timeout_seconds: float) -> Delivery | None:
        """Return the next message, or None if none arrives in time."""
        with suppress(Empty):
            return self._inbox.get(timeout=timeout_seconds)
        if self._cancelled.is_set() or not self._channel.is_open:
            raise ConnectionError("RabbitMQ stopped sending messages")
        return None

    def close(self) -> None:
        # It may be broken already, which is why it is being closed.
        with suppress(Exception):
            self._connection.close()

    def _on_message(self, channel, method, _properties, body: bytes) -> None:
        self._inbox.put(Delivery(channel, method.delivery_tag, body))
