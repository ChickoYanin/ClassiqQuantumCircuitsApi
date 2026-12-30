"""The link between a worker and the task it is running."""

from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True)
class Claim:
    """A worker's right to run one attempt of a task."""

    task_id: UUID
    qc: str
    attempt: int
    lease_token: UUID
