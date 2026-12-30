"""Settings of the worker."""

from typing import Self

from pydantic import Field, model_validator

from quantum_tasks.config.broker_settings import BrokerSettings


class WorkerSettings(BrokerSettings):
    shots: int = Field(default=1024, gt=0)
    max_qubits: int = Field(default=24, gt=0)
    # Every outcome in a result has one character per bit.
    max_classical_bits: int = Field(default=1000, gt=0)
    # RabbitMQ gives up on a worker that does not acknowledge within 30 minutes.
    execution_timeout_seconds: float = Field(default=300, gt=0, le=1200)

    lease_seconds: float = Field(default=30, gt=0)
    heartbeat_seconds: float = Field(default=10, gt=0)
    retry_delay_seconds: float = Field(default=5, ge=0)
    # Docker must wait longer than this before it kills the container.
    shutdown_grace_seconds: float = Field(default=20, ge=0)

    @model_validator(mode="after")
    def _lease_survives_a_missed_heartbeat(self) -> Self:
        if self.heartbeat_seconds * 2 > self.lease_seconds:
            raise ValueError("HEARTBEAT_SECONDS must be at most half of LEASE_SECONDS")
        return self
