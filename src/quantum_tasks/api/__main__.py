"""Runs the API server: python -m quantum_tasks.api"""

import uvicorn

from quantum_tasks.api.app import create_app
from quantum_tasks.config import ApiSettings
from quantum_tasks.runtime.logging import setup_logging


def main() -> None:
    settings = ApiSettings()
    setup_logging(settings.log_level)
    # log_config=None sends uvicorn's logs through ours.
    uvicorn.run(create_app(settings), host="0.0.0.0", port=8000, log_config=None)


if __name__ == "__main__":
    main()
