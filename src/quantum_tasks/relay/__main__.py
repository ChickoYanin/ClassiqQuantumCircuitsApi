"""Runs the relay: python -m quantum_tasks.relay"""

import logging

from quantum_tasks.config import RelaySettings
from quantum_tasks.database import create_db_engine
from quantum_tasks.relay.service import Relay
from quantum_tasks.repository import RelayRepository
from quantum_tasks.runtime.logging import setup_logging
from quantum_tasks.runtime.service_loop import stop_on_signals

logger = logging.getLogger(__name__)


def main() -> None:
    settings = RelaySettings()
    setup_logging(settings.log_level)
    engine = create_db_engine(settings)
    logger.info("Relay started")
    Relay(RelayRepository(engine), settings, stop_on_signals()).run()
    engine.dispose()
    logger.info("Relay stopped")


if __name__ == "__main__":
    main()
