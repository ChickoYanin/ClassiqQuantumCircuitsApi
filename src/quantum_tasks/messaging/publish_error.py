"""The error for messages that RabbitMQ did not take."""


class PublishError(Exception):
    """RabbitMQ did not confirm every message. Some may still have been queued."""
