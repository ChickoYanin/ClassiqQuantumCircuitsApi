"""Keeps track of which messages RabbitMQ has confirmed."""

from threading import Event

from pika.spec import Basic

from quantum_tasks.messaging.publish_error import PublishError


class Confirms:
    """Tracks RabbitMQ's answers to the messages numbered 1 to `count`.

    pika calls `on_confirm` and `on_return` one at a time, on a thread of its own.
    """

    def __init__(self, count: int) -> None:
        self._waiting = set(range(1, count + 1))
        self._error: str | None = None
        self._done = Event()

    def on_confirm(self, frame) -> None:
        answer = frame.method
        if isinstance(answer, Basic.Nack):
            self._fail("RabbitMQ could not store a message")
        elif answer.multiple:
            self._waiting = {tag for tag in self._waiting if tag > answer.delivery_tag}
        else:
            self._waiting.discard(answer.delivery_tag)
        if not self._waiting:
            self._done.set()

    def on_return(self, _channel, method, _properties, _body) -> None:
        # RabbitMQ also confirms a message it returns, but only after this.
        self._fail(f"RabbitMQ returned a message: {method.reply_text}")

    def wait(self, timeout_seconds: float) -> None:
        if not self._done.wait(timeout_seconds):
            raise PublishError("RabbitMQ did not confirm in time")
        if self._error:
            raise PublishError(self._error)

    def _fail(self, error: str) -> None:
        self._error = error
        self._done.set()
