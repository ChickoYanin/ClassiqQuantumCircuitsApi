"""Moves messages from the outbox to RabbitMQ, and rescues stuck tasks."""

import logging
from collections.abc import Sequence
from contextlib import suppress
from threading import Event
from time import monotonic
from uuid import UUID

from pika import Connection

from quantum_tasks.config import RelaySettings
from quantum_tasks.messaging import broker
from quantum_tasks.repository import RelayRepository
from quantum_tasks.runtime.service_loop import run_until_stopped

logger = logging.getLogger(__name__)

BATCH_SIZE = 100


class Relay:
    def __init__(self, repository: RelayRepository, settings: RelaySettings, stop: Event) -> None:
        self._repository = repository
        self._settings = settings
        self._stop = stop
        self._connection: Connection | None = None
        self._next_sweep = monotonic()

    def run(self) -> None:
        """Work until asked to stop, retrying whenever PostgreSQL or RabbitMQ fails."""
        run_until_stopped("Relay", self._work, self.close, self._stop)

    def _work(self) -> None:
        if not self.step():
            self._stop.wait(self._settings.poll_interval_seconds)

    def step(self) -> bool:
        """Do one round of work. Returns whether more is waiting already."""
        # The sweep comes first, as it does not need RabbitMQ.
        more_to_sweep = monotonic() >= self._next_sweep and self._sweep()
        # Connecting before reading the outbox avoids locking rows meanwhile.
        if self._connection is None or not self._connection.is_open:
            self._connection = broker.connect(self._settings.rabbitmq_url.get_secret_value())
        sent = self._repository.publish_outbox(self._publish, BATCH_SIZE)
        return more_to_sweep or sent == BATCH_SIZE

    def close(self) -> None:
        if self._connection is not None:
            # It may be broken already, which is why it is being closed.
            with suppress(Exception):
                self._connection.close()
            self._connection = None

    def _publish(self, task_ids: Sequence[UUID]) -> None:
        broker.publish(self._connection, task_ids)

    def _sweep(self) -> bool:
        """Requeue or fail stuck tasks. Returns whether there may be more of them."""
        expired = self._repository.requeue_expired(self._settings.max_attempts, BATCH_SIZE)
        for task_id in expired.requeued:
            logger.warning("Task requeued: its worker stopped", extra={"task_id": task_id})
        for task_id in expired.failed:
            logger.error("Task failed: its workers kept stopping", extra={"task_id": task_id})

        unannounced = self._repository.requeue_unannounced(
            self._settings.requeue_pending_after_seconds, BATCH_SIZE
        )
        for task_id in unannounced:
            logger.warning("Task requeued: pending for too long", extra={"task_id": task_id})

        more = BATCH_SIZE in (len(expired.requeued) + len(expired.failed), len(unannounced))
        if not more:
            self._next_sweep = monotonic() + self._settings.sweep_interval_seconds
        return more
