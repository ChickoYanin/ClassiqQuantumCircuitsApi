"""What a sweep for abandoned tasks did."""

from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True)
class SweepResult:
    requeued: list[UUID]
    failed: list[UUID]
