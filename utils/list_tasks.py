"""Show the number of tasks by status, and the most recent ones."""

import argparse
from datetime import UTC

from quantum_tasks.database import TaskStatus
from quantum_tasks.repository import TaskSummary
from utils.common import open_repository

ROW = "{:<36}  {:<9}  {:>8}  {:<19}  {:<19}  {}"
MAX_ERROR_LENGTH = 80


def main(args: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m utils.list_tasks", description=__doc__)
    parser.add_argument("--status", type=TaskStatus, choices=list(TaskStatus))
    parser.add_argument("--limit", type=int, default=20, help="tasks to show (default: 20)")
    options = parser.parse_args(args)
    if options.limit < 1:
        parser.error("--limit must be at least 1")

    with open_repository() as repository:
        counts = repository.count_by_status()
        recent = repository.list_recent(options.limit, options.status)

    print("  ".join(f"{status}: {counts[status]}" for status in TaskStatus))
    if recent:
        print()
        print(ROW.format("ID", "STATUS", "ATTEMPTS", "CREATED (UTC)", "FINISHED (UTC)", "ERROR"))
    for task in recent:
        print(_row(task).rstrip())


def _row(task: TaskSummary) -> str:
    # An error can span lines and quote a long circuit.
    error = " ".join((task.error or "").split())
    # It may also contain codes that control the terminal.
    error = "".join(char if char.isprintable() else "?" for char in error)
    if len(error) > MAX_ERROR_LENGTH:
        error = error[: MAX_ERROR_LENGTH - 3] + "..."
    times = [
        f"{time.astimezone(UTC):%Y-%m-%d %H:%M:%S}" if time else "-"
        for time in (task.created_at, task.finished_at)
    ]
    return ROW.format(str(task.id), task.status, task.attempts, *times, error)


if __name__ == "__main__":
    main()
