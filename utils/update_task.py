"""Change one task: put it back in the queue, or mark it as failed."""

import argparse
import sys
from uuid import UUID

from quantum_tasks.database import TaskStatus
from utils.common import confirm, open_repository


def main(args: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m utils.update_task", description=__doc__)
    parser.add_argument("task_id", type=UUID)
    parser.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    change = parser.add_mutually_exclusive_group(required=True)
    change.add_argument(
        "--requeue", action="store_true", help="run it again from the start, with all its attempts"
    )
    change.add_argument(
        "--fail", metavar="REASON", help="give up on an unfinished task; clients see the reason"
    )
    options = parser.parse_args(args)
    if options.fail is not None and not options.fail.strip():
        parser.error("--fail needs a reason")

    with open_repository() as repository:
        task = repository.get(options.task_id)
        if task is None:
            sys.exit("Task not found.")

        if options.requeue:
            question = "This task is completed. Delete its result and run it again?"
            if task.status == TaskStatus.COMPLETED and not options.yes and not confirm(question):
                sys.exit("Nothing was changed.")
            # The status is checked again, as the task may have changed since.
            changed = repository.force_requeue(task.id, expected=task.status)
        else:
            if task.status in (TaskStatus.COMPLETED, TaskStatus.FAILED):
                sys.exit(f"The task is already {task.status}. Nothing was changed.")
            changed = repository.force_fail(task.id, options.fail)

        if not changed:
            sys.exit("The task changed in the meantime. Nothing was changed, please try again.")
        print(f"Task {task.id}: {task.status} -> {repository.get(task.id).status}")


if __name__ == "__main__":
    main()
