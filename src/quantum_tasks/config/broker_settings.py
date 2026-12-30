"""Settings shared by the relay and the worker."""

from pydantic import Field, SecretStr

from quantum_tasks.config.settings import Settings


class BrokerSettings(Settings):
    """Shared by the components that move tasks through RabbitMQ."""

    rabbitmq_url: SecretStr
    max_attempts: int = Field(default=3, gt=0)
