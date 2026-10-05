"""Logging setup. `LOG_FORMAT=json` writes one JSON object per line (for log shippers or
`jq`); the default is readable text. Pass context with `extra={...}`: JSON output keeps each
extra as its own field, and text output appends them as key=value."""

import json
import logging
import logging.handlers
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

# Attributes every LogRecord has; anything else on a record came from `extra=`.
_STANDARD_ATTRS = frozenset(
    logging.LogRecord("", 0, "", 0, "", None, None).__dict__.keys() | {"message", "asctime"}
)


def record_extras(record: logging.LogRecord) -> dict[str, Any]:
    return {k: v for k, v in record.__dict__.items() if k not in _STANDARD_ATTRS}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        entry |= record_extras(record)
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str, ensure_ascii=False)


class TextFormatter(logging.Formatter):
    def __init__(self) -> None:
        super().__init__("%(asctime)s %(levelname)s %(name)s: %(message)s")

    def format(self, record: logging.LogRecord) -> str:
        text = super().format(record)
        extras = record_extras(record)
        if not extras:
            return text
        head, sep, tail = text.partition("\n")  # keep tracebacks after the context
        context = " ".join(f"{key}={value}" for key, value in extras.items())
        return f"{head} [{context}]{sep}{tail}"


LOG_FILE_BYTES = 5_000_000
LOG_FILE_COUNT = 5


def configure_logging(
    level: str, fmt: Literal["text", "json"] = "text", file: Path | None = None
) -> None:
    """Log to stderr and, if `file` is given, to a rotating file (5 x 5 MB)."""
    formatter = JsonFormatter() if fmt == "json" else TextFormatter()
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if file is not None:
        file.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(
            logging.handlers.RotatingFileHandler(
                file, maxBytes=LOG_FILE_BYTES, backupCount=LOG_FILE_COUNT, encoding="utf-8"
            )
        )
    for handler in handlers:
        handler.setFormatter(formatter)
    root = logging.getLogger()
    for old in root.handlers:
        if isinstance(old, logging.FileHandler):  # release the file; leave others alone
            old.close()
    root.handlers[:] = handlers
    root.setLevel(level)
    # httpx logs every request URL at INFO. Adzuna puts its API key in the URL. httpx2 (used
    # by the Anthropic SDK) does the same.
    for name in ("httpx", "httpcore", "httpx2", "httpcore2"):
        logging.getLogger(name).setLevel(logging.WARNING)
