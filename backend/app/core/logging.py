"""Structured (JSON) logging for the StayMate application.

Exception messages are deliberately never logged: they can contain guest
data or credentials. Only the exception type and stack locations are kept.
"""

import json
import logging
import os
import sys
import traceback
from contextvars import ContextVar
from datetime import datetime, timezone

LOGGER_NAME = "staymate"

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)

# Only these `extra=` keys are written, so data cannot reach logs by accident.
EXTRA_FIELDS = ("method", "route", "status_code", "duration_ms", "tool_name")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "timestamp": datetime.fromtimestamp(
                record.created, tz=timezone.utc
            ).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": request_id_var.get(),
        }

        for field in EXTRA_FIELDS:
            if hasattr(record, field):
                entry[field] = getattr(record, field)

        if record.exc_info and record.exc_info[0]:
            entry["exception_type"] = record.exc_info[0].__name__
            entry["stack"] = [
                f"{frame.filename}:{frame.lineno} in {frame.name}"
                for frame in traceback.extract_tb(record.exc_info[2])
            ]

        return json.dumps(entry)


def configure_logging() -> None:
    """Configure the application logger. Safe to call more than once."""
    logger = logging.getLogger(LOGGER_NAME)

    level = os.getenv("LOG_LEVEL", "INFO").upper()
    logger.setLevel(level if isinstance(logging.getLevelName(level), int) else "INFO")

    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)

    logger.propagate = False
