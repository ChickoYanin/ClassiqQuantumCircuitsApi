"""Settings of the relay."""

from pydantic import Field

from quantum_tasks.config.broker_settings import BrokerSettings


class RelaySettings(BrokerSettings):
    poll_interval_seconds: float = Field(default=0.5, gt=0)
    sweep_interval_seconds: float = Field(default=10, gt=0)
    requeue_pending_after_seconds: float = Field(default=600, gt=0)
