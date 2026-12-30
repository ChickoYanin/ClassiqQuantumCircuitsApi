"""Every repository in one, for tests that follow a task through several components."""

from quantum_tasks.repository import (
    AdminRepository,
    ApiRepository,
    RelayRepository,
    WorkerRepository,
)


class AllRepositories(ApiRepository, WorkerRepository, RelayRepository, AdminRepository):
    pass
