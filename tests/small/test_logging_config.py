"""Tests for the standard-library logging setup."""

import json
import logging

from openpipe.logging_config import configure_logging


def test_json_format_emits_extra_context(capsys):
    configure_logging(level="INFO", log_format="json")

    logging.getLogger("tests.json").info("something_happened", extra={"user_id": 42})

    payload = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert payload["message"] == "something_happened"
    assert payload["level"] == "INFO"
    assert payload["user_id"] == 42  # noqa: PLR2004


def test_console_format_is_human_readable(capsys):
    configure_logging(level="DEBUG", log_format="console")

    logging.getLogger("tests.console").debug("hello")

    assert "DEBUG" in capsys.readouterr().out


def test_quiet_loggers_are_limited():
    configure_logging(level="DEBUG", quiet_loggers={"noisy": "ERROR"})

    assert logging.getLogger("noisy").level == logging.ERROR


def test_configure_logging_is_idempotent():
    configure_logging()
    configure_logging()

    assert len(logging.getLogger().handlers) == 1
