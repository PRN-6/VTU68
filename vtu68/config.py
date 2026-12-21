"""Environment-driven configuration for VTU68 (zero hardcoded secrets or personal info)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _parse_int(value: str | None, default: int, *, minimum: int = 0, maximum: int = 10_000) -> int:
    if value is None or value.strip() == "":
        return default
    try:
        num = int(value.strip())
    except ValueError:
        return default
    return max(minimum, min(maximum, num))


def _parse_float(value: str | None, default: float, *, minimum: float = 0.0, maximum: float = 120.0) -> float:
    if value is None or value.strip() == "":
        return default
    try:
        num = float(value.strip())
    except ValueError:
        return default
    return max(minimum, min(maximum, num))


def _parse_list(value: str | None) -> list[str]:
    if not value:
        return []
    return [part.strip() for part in value.split(",") if part.strip()]


def load_dotenv_file(env_path: Path) -> None:
    """Minimal .env loader for local development without extra dependencies."""
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


@dataclass(slots=True)
class Config:
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    vtu_portal_url: str = "https://vtu.internyet.in/internships"
    vtu_api_base_url: str = "https://vtuapi.internyet.in/api"
    timezone: str = "Asia/Kolkata"
    min_match_score: int = 0
    include_stipend_free: bool = False
    notify_under_scrutiny: bool = False
    notify_on_meaningful_update: bool = False
    notify_on_error: bool = True
    error_alert_cooldown_minutes: int = 360
    excluded_keywords: list[str] = field(default_factory=list)
    extra_preferred_keywords: list[str] = field(default_factory=list)
    request_delay_seconds: float = 0.35
    http_timeout_seconds: float = 25.0
    max_retries: int = 3
    detail_refresh_batch_size: int = 15
    log_level: str = "INFO"

    @property
    def tzinfo(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    @property
    def telegram_configured(self) -> bool:
        return bool(self.telegram_bot_token.strip() and self.telegram_chat_id.strip())

    @property
    def vtu_origin_url(self) -> str:
        base = self.vtu_portal_url.rstrip("/")
        if "/internships" in base:
            return base.split("/internships", 1)[0]
        return base

    def secrets_to_redact(self) -> list[str]:
        items = [self.telegram_bot_token.strip(), self.telegram_chat_id.strip()]
        return [s for s in items if len(s) >= 5]

    @classmethod
    def from_env(cls, *, load_dotenv: bool = True) -> Config:
        if load_dotenv:
            load_dotenv_file(Path.cwd() / ".env")
        tz_name = (os.getenv("TIMEZONE") or "Asia/Kolkata").strip()
        ZoneInfo(tz_name)  # Validate timezone immediately
        return cls(
            telegram_bot_token=(os.getenv("TELEGRAM_BOT_TOKEN") or "").strip(),
            telegram_chat_id=(os.getenv("TELEGRAM_CHAT_ID") or "").strip(),
            vtu_portal_url=(os.getenv("VTU_PORTAL_URL") or "https://vtu.internyet.in/internships").strip().rstrip("/"),
            vtu_api_base_url=(os.getenv("VTU_API_BASE_URL") or "https://vtuapi.internyet.in/api").strip().rstrip("/"),
            timezone=tz_name,
            min_match_score=_parse_int(os.getenv("MIN_MATCH_SCORE"), 0, minimum=0, maximum=100),
            include_stipend_free=_parse_bool(os.getenv("INCLUDE_STIPEND_FREE"), False),
            notify_under_scrutiny=_parse_bool(os.getenv("NOTIFY_UNDER_SCRUTINY"), False),
            notify_on_meaningful_update=_parse_bool(os.getenv("NOTIFY_ON_MEANINGFUL_UPDATE"), False),
            notify_on_error=_parse_bool(os.getenv("NOTIFY_ON_ERROR"), True),
            error_alert_cooldown_minutes=_parse_int(os.getenv("ERROR_ALERT_COOLDOWN_MINUTES"), 360, minimum=10, maximum=10080),
            excluded_keywords=_parse_list(os.getenv("EXCLUDED_KEYWORDS")),
            extra_preferred_keywords=_parse_list(os.getenv("EXTRA_PREFERRED_KEYWORDS")),
            request_delay_seconds=_parse_float(os.getenv("REQUEST_DELAY_SECONDS"), 0.35, minimum=0.0, maximum=10.0),
            http_timeout_seconds=_parse_float(os.getenv("HTTP_TIMEOUT_SECONDS"), 25.0, minimum=5.0, maximum=120.0),
            max_retries=_parse_int(os.getenv("MAX_RETRIES"), 3, minimum=0, maximum=6),
            detail_refresh_batch_size=_parse_int(os.getenv("DETAIL_REFRESH_BATCH_SIZE"), 15, minimum=0, maximum=100),
            log_level=(os.getenv("LOG_LEVEL") or "INFO").strip().upper(),
        )
