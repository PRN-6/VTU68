from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from vtu68.config import Config

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def load_fixture(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))


@pytest.fixture
def sample_today() -> date:
    return date(2026, 12, 21)


@pytest.fixture
def test_config() -> Config:
    return Config(
        telegram_bot_token="123456:FAKE_TEST_TOKEN_SECRET",
        telegram_chat_id="987654321",
        timezone="Asia/Kolkata",
        request_delay_seconds=0.0,
        detail_refresh_batch_size=0,
        notify_on_error=True,
    )


@pytest.fixture
def detail_fullstack_json() -> dict[str, Any]:
    return load_fixture("detail_fullstack_open.json")["data"]


@pytest.fixture
def detail_marketing_json() -> dict[str, Any]:
    return load_fixture("detail_digital_marketing.json")["data"]


@pytest.fixture
def detail_web_exp_json() -> dict[str, Any]:
    return load_fixture("detail_web_exp.json")["data"]


@pytest.fixture
def detail_paid_json() -> dict[str, Any]:
    return load_fixture("detail_paid_software.json")["data"]
