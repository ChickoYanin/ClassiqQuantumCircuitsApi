"""A message received from RabbitMQ."""

import logging
from uuid import UUID

from pika.adapters.thread_safe_connection import Channel

logger = logging.getLogger(__name__)


class Delivery:
    def __init__(self, channel: Channel, tag: int, body: bytes) -> None:
        self._channel = channel
        self._tag = tag
        self._body = body

    @property
    def task_id(self) -> UUID | None:
        """None if the message is not a task ID, so did not come from the relay."""
        try:
            return UUID(self._body.decode())
        except ValueError:
            return None

    def acknowledge(self) -> None:
        """Tell RabbitMQ that the message has been dealt with."""
        try:
            self._channel.basic_ack(self._tag)
        except Exception as error:
            # RabbitMQ will deliver it again, and the claim will then be refused.
            logger.warning("Could not acknowledge a message", extra={"reason": repr(error)})
