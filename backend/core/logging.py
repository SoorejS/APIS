"""Structured metadata only: queries, prompts, provider bodies and credentials are excluded."""

import json
import logging
from backend.core.time import rfc3339, utcnow


class JsonFormatter(logging.Formatter):
    def format(self, record):
        fields = {
            "time": rfc3339(utcnow()),
            "level": record.levelname,
            "event": record.getMessage(),
        }
        for key in [
            "request_id",
            "method",
            "path",
            "status_code",
            "duration_ms",
            "task_id",
            "error_type",
        ]:
            if hasattr(record, key):
                fields[key] = getattr(record, key)
        return json.dumps(fields)


def configure_logging():
    logger = logging.getLogger("apis")
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
