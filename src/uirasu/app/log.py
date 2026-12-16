"""Structured JSON logging with secret redaction (#57).

``JsonFormatter`` writes one JSON object per log record: time (UTC, ISO 8601), level, logger,
message, the ``extra`` fields given to the call, and the exception when there is one. Secrets
never reach the output:

- a field whose name looks secret (``token``, ``secret``, ``password``, ``api_key``,
  ``authorization``, ``cookie``, ``session``) is replaced by ``[redacted]``;
- inside every text (the message, field values, tracebacks): bearer and basic credentials,
  Telegram bot tokens (also inside ``/bot<token>/`` URLs), Discord webhook tokens, ``sk-``/``ghp_``
  API keys, passwords in URLs (``user:pass@``), ``name: value`` or ``name=value`` pairs whose name
  looks secret, and secret-looking URL query parameters are replaced by ``[redacted]``.

``configure(level)`` installs the formatter on the root logger.
"""

from __future__ import annotations

import json
import logging
import re
import sys
from datetime import UTC, datetime
from typing import Any, TextIO

__all__ = ["REDACTED", "JsonFormatter", "configure", "redact"]

REDACTED = "[redacted]"
_SECRET_NAME = re.compile(
    r"token|secret|passw(or)?d|api[_-]?key|authorization|cookie|session", re.IGNORECASE
)
_SECRET_TEXT = (
    re.compile(r"(?i)\b(?:bearer|basic)\s+[A-Za-z0-9._~+/=-]+"),
    re.compile(r"(?<![0-9])\d{6,12}:[A-Za-z0-9_-]{30,}"),  # Telegram bot token, also after /bot
    re.compile(r"\b(?:sk|pk|rk)-[A-Za-z0-9_-]{16,}\b"),  # API keys such as OpenAI's
    re.compile(r"\bph[cx]_[A-Za-z0-9_-]{16,}\b"),  # PostHog project & personal API keys
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),  # GitHub tokens
)
_SECRET_PAIR = re.compile(
    r"(?i)\b((?:x-)?(?:api[_-]?key|apikey|token|secret|passw(?:or)?d|pwd)\s*[:=]\s*)"
    r"(?!\[redacted\])[^\s,;&\"']+"
)
_URL_PASSWORD = re.compile(r"(?i)(\b[a-z][a-z0-9+.-]*://[^/\s:@]+:)[^/\s@]+(@)")
_WEBHOOK = re.compile(r"(?i)(/api/webhooks/\d+/)[A-Za-z0-9_-]+")
# Query parameters are matched simply and their names checked in Python, so no pattern backtracks.
_QUERY_PARAM = re.compile(r"([?&])([A-Za-z0-9_.-]{1,64})=([^&#\s]+)")
_SECRET_PARAM = re.compile(r"token|secret|key|signature|password|auth", re.IGNORECASE)
_STANDARD = frozenset(vars(logging.LogRecord("", 0, "", 0, "", None, None))) | {
    "message",
    "asctime",
    "taskName",
}


def _redact_param(match: re.Match[str]) -> str:
    separator, name, value = match.groups()
    return f"{separator}{name}={REDACTED if _SECRET_PARAM.search(name) else value}"


def redact(text: str) -> str:
    """``text`` with every recognizable secret replaced by ``[redacted]``."""
    for pattern in _SECRET_TEXT:
        text = pattern.sub(REDACTED, text)
    text = _URL_PASSWORD.sub(lambda m: m.group(1) + REDACTED + m.group(2), text)
    text = _WEBHOOK.sub(lambda m: m.group(1) + REDACTED, text)
    text = _QUERY_PARAM.sub(_redact_param, text)
    return _SECRET_PAIR.sub(lambda m: m.group(1) + REDACTED, text)


def _clean(name: str, value: Any) -> Any:
    if _SECRET_NAME.search(name):
        return REDACTED
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {str(k): _clean(str(k), v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_clean(name, v) for v in value]
    if value is None or isinstance(value, bool | int | float):
        return value
    return redact(str(value))


class JsonFormatter(logging.Formatter):
    """One JSON object per line, secrets redacted."""

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": redact(record.getMessage()),
        }
        for name, value in vars(record).items():
            if name not in _STANDARD and not name.startswith("_"):
                entry[name] = _clean(name, value)
        if record.exc_info:
            entry["error"] = redact(self.formatException(record.exc_info))
        return json.dumps(entry, ensure_ascii=False, sort_keys=True)


def configure(level: int = logging.INFO, stream: TextIO | None = None) -> None:
    """Send every log record to ``stream`` (stderr) as redacted JSON."""
    handler = logging.StreamHandler(stream if stream is not None else sys.stderr)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
