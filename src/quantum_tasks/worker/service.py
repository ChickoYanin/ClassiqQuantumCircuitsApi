"""Takes tasks from RabbitMQ, runs their circuits and saves the outcomes."""

import logging
import socket
from collections.abc import Callable
from threading import Event
from time import monotonic, sleep
from uuid import UUID

from sqlalchemy.exc import InterfaceError, OperationalError

from quantum_tasks.config import WorkerSettings
from quantum_tasks.repository import Claim, WorkerRepository
from quantum_tasks.runtime.service_loop import (
    FIRST_RETRY_SECONDS,
    MAX_RETRY_SECONDS,
    run_until_stopped,
)
from quantum_tasks.worker.circuit_error import CircuitError
from quantum_tasks.worker.circuit_process import CircuitProcess
from quantum_tasks.worker.delivery import Delivery
from quantum_tasks.worker.execution_crash import ExecutionCrash
from quantum_tasks.worker.task_consumer import TaskConsumer

logger = logging.getLogger(__name__)

CRASH_ERROR = "The circuit could not be run because of an internal error."
# How often to look for a new message or a request to stop.
POLL_SECONDS = 0.5
# About as long as a database restart takes.
SAVE_RETRY_SECONDS = (1, 2, 4, 8)


class Worker:
    def __init__(self, repository: WorkerRepository, settings: WorkerSettings, stop: Event) -> None:
        self._repository = repository
        self._settings = settings
        self._stop = stop
        self._consumer: TaskConsumer | None = None
        # In Docker this is the container's ID.
        self._worker_id = socket.gethostname()

    def run(self) -> None:
        """Work until asked to stop, retrying whenever PostgreSQL or RabbitMQ fails."""
        run_until_stopped("Worker", self.step, self.close, self._stop)

    def step(self) -> None:
        """Wait briefly for a message, and deal with it if there is one."""
        if self._consumer is None:
            self._consumer = TaskConsumer(self._settings.rabbitmq_url.get_secret_value())
        delivery = self._consumer.receive(POLL_SECONDS)
        if delivery is not None:
            self._handle(delivery)
            # Only now, so that a message is delivered again if this worker dies.
            delivery.acknowledge()

    def close(self) -> None:
        if self._consumer is not None:
            self._consumer.close()
            self._consumer = None

    def _handle(self, delivery: Delivery) -> None:
        task_id = delivery.task_id
        if task_id is None:
            logger.error("Message ignored: it is not a task ID")
            return

        claim = self._claim(task_id)
        if claim is None:
            logger.info(
                "Message ignored: the task is not pending",
                extra={"task_id": task_id, "worker_id": self._worker_id},
            )
            return

        log = logging.LoggerAdapter(
            logger,
            {"task_id": task_id, "attempt": claim.attempt, "worker_id": self._worker_id},
            merge_extra=True,
        )
        log.info("Task claimed")
        started = monotonic()
        try:
            result = self._execute(claim, log)
        except CircuitError as error:
            message = error.client_message
            if self._save(lambda: self._repository.fail(claim, message), log):
                log.warning("Task failed: %s", error.summary)
        except ExecutionCrash as crash:
            log.warning("Execution crashed", extra={"reason": crash.reason, "trace": crash.trace})
            self._retry_or_fail(claim, log)
        else:
            if result is not None:
                seconds = round(monotonic() - started, 3)
                if self._save(lambda: self._repository.complete(claim, result), log):
                    log.info("Task completed", extra={"seconds": seconds})

    def _claim(self, task_id: UUID) -> Claim | None:
        """Claim the task, and wait for the database if it is unavailable.

        The message is kept meanwhile. Returning it for every try would lose it,
        because RabbitMQ deletes a message that was returned 20 times.
        """
        retry_seconds = FIRST_RETRY_SECONDS
        while True:
            try:
                return self._repository.claim(task_id, self._settings.lease_seconds)
            except (OperationalError, InterfaceError) as error:
                logger.warning(
                    "Could not claim the task, retrying in %s s",
                    retry_seconds,
                    extra={
                        "task_id": task_id,
                        "worker_id": self._worker_id,
                        "reason": repr(error),
                    },
                )
                if self._stop.wait(retry_seconds):
                    raise
                retry_seconds = min(retry_seconds * 2, MAX_RETRY_SECONDS)

    def _execute(self, claim: Claim, log: logging.LoggerAdapter) -> dict[str, int] | None:
        """Run the circuit while renewing the lease. Returns None if the task was given up."""
        settings = self._settings
        now = monotonic()
        time_limit = now + settings.execution_timeout_seconds
        next_renewal = now + settings.heartbeat_seconds
        stop_limit = None

        limits = (settings.max_qubits, settings.max_classical_bits)
        with CircuitProcess(claim.qc, settings.shots, *limits) as process:
            while not process.wait(min(POLL_SECONDS, time_limit - now, next_renewal - now)):
                now = monotonic()
                if now >= time_limit:
                    limit = f"{settings.execution_timeout_seconds:g}"
                    raise CircuitError(f"The circuit ran longer than the limit of {limit} seconds")

                if now >= next_renewal:
                    if not self._renew_lease(claim, log):
                        return None
                    next_renewal = now + settings.heartbeat_seconds

                if self._stop.is_set():
                    if stop_limit is None:
                        stop_limit = now + settings.shutdown_grace_seconds
                        log.info("Stopping: waiting for the task to finish")
                    if now >= stop_limit:
                        self._release(claim, log)
                        return None
            return process.result()

    def _renew_lease(self, claim: Claim, log: logging.LoggerAdapter) -> bool:
        """Returns whether the task still belongs to this worker."""
        try:
            renewed = self._repository.renew_lease(claim, self._settings.lease_seconds)
        except (OperationalError, InterfaceError) as error:
            # The lease lasts for several renewals, so the next one may still be in time.
            log.warning("Could not renew the lease", extra={"reason": repr(error)})
            return True
        if renewed:
            log.debug("Lease renewed")
        else:
            log.warning("Task given up: its lease was lost")
        return renewed

    def _release(self, claim: Claim, log: logging.LoggerAdapter) -> None:
        if self._save(lambda: self._repository.release(claim), log):
            log.info("Task given back: the worker is stopping")

    def _retry_or_fail(self, claim: Claim, log: logging.LoggerAdapter) -> None:
        """After a crash, try again later, unless this was the last attempt."""
        delay_seconds = self._settings.retry_delay_seconds
        if claim.attempt < self._settings.max_attempts:
            if self._save(lambda: self._repository.requeue(claim, delay_seconds), log):
                log.info("Task will be retried", extra={"delay_seconds": delay_seconds})
        elif self._save(lambda: self._repository.fail(claim, CRASH_ERROR), log):
            log.error("Task failed: it crashed on its last attempt")

    def _save(self, save: Callable[[], bool], log: logging.LoggerAdapter) -> bool:
        """Store an outcome, trying again for a while if the database is unavailable.

        If that does not help, the lease expires and the relay requeues the task.
        """
        for retry_seconds in (*SAVE_RETRY_SECONDS, None):
            try:
                saved = save()
                break
            except (OperationalError, InterfaceError) as error:
                if retry_seconds is None:
                    log.error("Could not save the outcome", extra={"reason": repr(error)})
                    raise
                log.warning(
                    "Could not save the outcome, retrying in %s s",
                    retry_seconds,
                    extra={"reason": repr(error)},
                )
                # Not cut short by a request to stop, because the work is already done.
                sleep(retry_seconds)
        if not saved:
            log.warning("Outcome discarded: the lease was lost")
        return saved
