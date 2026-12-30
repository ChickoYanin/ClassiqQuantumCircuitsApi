"""Delete all tasks, or only those with a given status."""

import argparse
import sys

from quantum_tasks.database import TaskStatus
from utils.common import confirm, open_repository


def main(args: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m utils.clear_tasks", description=__doc__)
    parser.add_argument("--status", type=TaskStatus, choices=list(TaskStatus))
    parser.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    options = parser.parse_args(args)

    kind = f"{options.status} tasks" if options.status else "tasks"
    with open_repository() as repository:
        counts = repository.count_by_status()
        count = counts[options.status] if options.status else sum(counts.values())
        if count == 0:
            print(f"There are no {kind}.")
            return
        question = f"Permanently delete all {kind} ({count} now)?"
        if not options.yes and not confirm(question):
            sys.exit("Nothing was deleted.")
        # Can differ from the number above, because tasks keep changing meanwhile.
        print(f"Deleted {kind}: {repository.delete_all(options.status)}")


if __name__ == "__main__":
    main()
