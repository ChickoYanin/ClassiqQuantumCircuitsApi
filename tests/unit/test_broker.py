"""Tests of what broker.py logs about connections, without RabbitMQ."""

import pytest

from quantum_tasks.messaging import broker

# Only needed by the tests that are commented out:
# from pika.exceptions import ConnectionClosedByBroker, ConnectionClosedByClient


def test_failed_connection_is_logged_with_its_reason_but_not_the_password(caplog):
    with pytest.raises(Exception):  # noqa: B017, since pika raises several types
        broker.connect("amqp://user:hunter2@127.0.0.1:1/")

    [record] = [r for r in caplog.records if r.message == "Could not connect to RabbitMQ"]
    assert (record.levelname, record.host, record.port) == ("ERROR", "127.0.0.1", 1)
    assert "Connection refused" in record.reason
    assert "hunter2" not in str([vars(r) for r in caplog.records])


# @pytest.mark.parametrize(
#     ("reason", "level", "message"),
#     [
#         (ConnectionClosedByClient(200, "bye"), "INFO", "Disconnected from RabbitMQ"),
#         (ConnectionClosedByBroker(320, "stop"), "WARNING", "Lost the connection to RabbitMQ"),
#     ],
# )
# def test_expected_and_unexpected_disconnects_look_different(caplog, reason, level, message):
#     caplog.set_level("INFO")
#
#     broker._log_disconnect(None, reason)
#
#     [record] = caplog.records
#     assert (record.levelname, record.message) == (level, message)
