"""
Module for Service Configuration and Initialization.

This module is responsible for:
    - Loading the configuration from a specified YAML file
    - Initializing logging settings using the standard `logging` module

Logging is configured through `openpipe.logging_config`, using the ``logging`` section of settings.yml.
"""

import logging
from functools import lru_cache
from pathlib import Path

from dynaconf import Dynaconf

from openpipe.logging_config import configure_logging


logger = logging.getLogger(__name__)


basepath = Path(__file__).parent
config_path = basepath / "settings.yml"


settings = Dynaconf(
    root_path=basepath,
    settings_files=[config_path],
    envvar_prefix="OPENPIPE",
    env_switcher="OPENPIPE_ENV",
    environments=True,
)


@lru_cache
def initialize_logging() -> None:
    """
    Initialize logging for the whole application.

    This function is cached to ensure that logging is only initialized once.
    """
    configure_logging(
        level=settings.logging.log_level,
        log_format=settings.logging.log_format,
        quiet_loggers={
            "urllib3": "INFO",
            "multipart": "INFO",
            "uvicorn": "ERROR",
            "uvicorn.access": "ERROR",
            "uvicorn.error": "ERROR",
        },
    )
    logger.info(
        "configuration_loaded_successfully",
        extra={"env": settings.current_env, "config_file": str(config_path)},
    )
