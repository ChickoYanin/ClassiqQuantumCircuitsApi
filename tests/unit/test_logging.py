"""Tests of the JSON log format."""

import json
import logging

from quantum_tasks.runtime.json_formatter import JsonFormatter

# Only needed by the tests that are commented out:
# import sys


def format_record(**fields):
    record = logging.makeLogRecord({"name": "test", "levelname": "INFO", **fields})
    return json.loads(JsonFormatter().format(record))


def test_extra_fields_are_included():
    """`task_id` and similar fields are what makes the logs searchable."""
    entry = format_record(msg="Task %s", args=("submitted",), task_id="123")

    time = entry.pop("time")
    assert time.endswith("+00:00")
    assert entry == {
        "level": "INFO",
        "logger": "test",
        "message": "Task submitted",
        "task_id": "123",
    }


# def test_exceptions_stay_on_one_line():
#     """A traceback split over many lines would become many separate log entries."""
#     try:
#         raise ValueError("broken")
#     except ValueError:
#         record = logging.makeLogRecord({"msg": "Failed", "exc_info": sys.exc_info()})
#
#     line = JsonFormatter().format(record)
#
#     assert "\n" not in line
#     assert "ValueError: broken" in json.loads(line)["exception"]
