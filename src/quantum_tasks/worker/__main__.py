"""Runs a worker: python -m quantum_tasks.worker"""

import logging

from quantum_tasks.config import WorkerSettings
from quantum_tasks.database import create_db_engine
from quantum_tasks.repository import WorkerRepository
from quantum_tasks.runtime.logging import setup_logging
from quantum_tasks.runtime.service_loop import stop_on_signals
from quantum_tasks.worker.circuit_process import warm_up
from quantum_tasks.worker.service import Worker

logger = logging.getLogger(__name__)


def main() -> None:
    settings = WorkerSettings()
    setup_logging(settings.log_level)
    engine = create_db_engine(settings)
    logger.info("Worker started, loading Qiskit")
    warm_up()
    logger.info("Qiskit loaded")
    Worker(WorkerRepository(engine), settings, stop_on_signals()).run()
    engine.dispose()
    logger.info("Worker stopped")


if __name__ == "__main__":
    main()
