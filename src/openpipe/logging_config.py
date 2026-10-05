"""
Logging setup built on the standard library `logging` module.

Two output formats are supported:

- ``console``: human readable, for development.
- ``json``: one JSON object per line, for production log shippers.

Extra context can be attached to any record with the ``extra`` argument:

    logger.info("user_created", extra={"user_id": 42})
"""

import json
import logging
import logging.config
import sys
import time
from typing import Any


# Attributes every LogRecord has; anything else came from ``extra=`` and is emitted as context.
_RESERVED = frozenset(logging.makeLogRecord({}).__dict__) | {"message", "asctime", "taskName"}

CONSOLE_FORMAT = "%(asctime)s %(levelname)-8s %(name)s: %(message)s"


class JsonFormatter(logging.Formatter):
    """Format log records as single-line JSON documents."""

    def format(self, record: logging.LogRecord) -> str:
        """Serialize `record` (and any ``extra`` context) to JSON."""
        payload: dict[str, Any] = {
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created)) + f".{int(record.msecs):03d}Z",
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        payload.update({k: v for k, v in record.__dict__.items() if k not in _RESERVED})
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def configure_logging(
    level: str = "INFO",
    log_format: str = "console",
    quiet_loggers: dict[str, str] | None = None,
) -> None:
    """
    Configure the root logger.

    Safe to call several times: the configuration is replaced, never duplicated.

    Args:
        level: Root log level name (``DEBUG``, ``INFO``...).
        log_format: ``console`` or ``json``.
        quiet_loggers: Mapping of logger name to the (higher) level it should be limited to.
    """
    formatter = (
        {"()": f"{__name__}.JsonFormatter"} if log_format == "json" else {"format": CONSOLE_FORMAT}
    )
    logging.config.dictConfig(
        {
            "version": 1,
            "disable_existing_loggers": False,
            "formatters": {"default": formatter},
            "handlers": {
                "stdout": {
                    "class": "logging.StreamHandler",
                    "stream": sys.stdout,
                    "formatter": "default",
                },
            },
            "root": {"level": level.upper(), "handlers": ["stdout"]},
            "loggers": {name: {"level": lvl.upper()} for name, lvl in (quiet_loggers or {}).items()},
        },
    )
