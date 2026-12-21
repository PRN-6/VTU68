"""Secret redaction, logging setup, and safe URL validation."""

from __future__ import annotations

import logging
import re
from typing import Iterable
from urllib.parse import urlparse

BOT_URL_TOKEN_RE = re.compile(r"(https://api\.telegram\.org/bot)([^/\s\"']+)")


def redact_text(text: str, secrets: Iterable[str] = ()) -> str:
    """Scrub Telegram tokens, chat IDs, and bot URLs from logs or persisted errors."""
    if not text:
        return text
    sanitized = BOT_URL_TOKEN_RE.sub(r"\1[REDACTED]", text)
    for secret in secrets:
        if secret and len(secret) >= 5 and secret in sanitized:
            sanitized = sanitized.replace(secret, "[REDACTED]")
    return sanitized


class SecretRedactionFilter(logging.Filter):
    def __init__(self, secrets: Iterable[str]) -> None:
        super().__init__()
        self._secrets = tuple(s for s in secrets if s and len(s) >= 5)

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
            redacted = redact_text(rendered, self._secrets)
            if redacted != rendered:
                record.msg = redacted
                record.args = ()
        except Exception:
            pass
        return True


def configure_logging(level: str = "INFO", secrets: Iterable[str] = ()) -> None:
    root = logging.getLogger()
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    filt = SecretRedactionFilter(secrets)

    if not root.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(
            logging.Formatter("%(asctime)s | %(levelname)-7s | %(name)s | %(message)s", "%Y-%m-%d %H:%M:%S")
        )
        root.addHandler(handler)

    for handler in root.handlers:
        handler.filters = [f for f in handler.filters if not isinstance(f, SecretRedactionFilter)]
        handler.addFilter(filt)

    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


def validate_http_url(raw: str | None) -> str | None:
    """Return a clean http(s) URL if valid and safe, otherwise None."""
    if not raw or not isinstance(raw, str):
        return None
    candidate = raw.strip()
    if not candidate or candidate.lower() in {"n/a", "na", "none", "null", "-", "nil"}:
        return None
    if any(ch.isspace() for ch in candidate):
        return None
    parsed = urlparse(candidate)
    if parsed.scheme.lower() not in {"http", "https"}:
        return None
    host = (parsed.hostname or "").strip()
    if not host or ("." not in host and host != "localhost"):
        return None
    return candidate
