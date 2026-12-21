from __future__ import annotations

from typing import Any

from vtu68.monitor import run_scan
from vtu68.scraper import FetchStats
from vtu68.storage import empty_state
from vtu68.telegram import TelegramSendResult


class FakeTelegram:
    def __init__(self, fail_next: int = 0) -> None:
        self.sent: list[dict[str, Any]] = []
        self.fail_next = fail_next

    async def send_message(self, *, chat_id: str, text: str, buttons=None, **_kw) -> TelegramSendResult:
        if self.fail_next > 0:
            self.fail_next -= 1
            return TelegramSendResult(ok=False, error="Temporary network failure")
        self.sent.append({"chat_id": chat_id, "text": text, "buttons": buttons or []})
        return TelegramSendResult(ok=True, message_id=len(self.sent))


class FakeAPI:
    def __init__(self, items: list[dict[str, Any]]) -> None:
        self._items = items
        self.stats = FetchStats()

    async def fetch_all_listings(self, **_kw) -> list[dict[str, Any]]:
        self.stats.api_requests += 1
        self.stats.rate_limit_remaining = 292
        return self._items

    async def fetch_internship_detail(self, slug: str) -> dict[str, Any]:
        self.stats.api_requests += 1
        return next(x for x in self._items if x["slug"] == slug)


def _listing(iid: int, slug: str, title: str, *, under_scrutiny: bool = False) -> dict[str, Any]:
    return {
        "id": iid,
        "slug": slug,
        "title": title,
        "type": "Free",
        "fee": None,
        "stipend": None,
        "duration": "3",
        "total_positions": None,
        "deadline": "2099-12-31",
        "description": "React, Python, FastAPI, Node.js, Tailwind CSS web application engineering.",
        "work_mode": "Remote",
        "is_job_offer": False,
        "job_offer_package": None,
        "company": {
            "name": "Demo Labs",
            "slug": "demo-labs",
            "website_url": "https://demolabs.example",
            "is_application_enabled": True,
            "is_under_scrutiny": under_scrutiny,
            "status": {"value": 4 if under_scrutiny else 2, "label": "Re-submitted" if under_scrutiny else "Published"},
        },
        "skills": ["React.js", "Python", "FastAPI"],
        "tags": ["Web Development"],
        "categories": ["Software"],
        "is_closed_or_removed": False,
        "is_application_enabled": True,
    }


async def test_baseline_new_reopen_dedupe_and_retry_flow(test_config) -> None:
    state = empty_state()
    tg = FakeTelegram()

    items = [_listing(1, "1-fs", "Full Stack Intern"), _listing(2, "2-ai", "AI Engineer Intern", under_scrutiny=True)]

    # 1. Baseline sends ONE summary
    r1 = await run_scan(state, test_config, api_client=FakeAPI(items), telegram_client=tg)
    assert r1.is_baseline is True
    assert r1.matching_count == 2
    assert r1.open_matching_count == 1
    assert r1.under_scrutiny_matching_count == 1
    assert len(tg.sent) == 1
    assert "BASELINE SCAN COMPLETE" in tg.sent[0]["text"]

    # 2. Repeat sends nothing
    r2 = await run_scan(state, test_config, api_client=FakeAPI(items), telegram_client=tg)
    assert r2.notifications_sent == 0
    assert len(tg.sent) == 1

    # 3. New listing with transient Telegram failure queues retry across runs
    items.append(_listing(3, "3-be", "Backend Python Developer Intern"))
    tg.fail_next = 1
    r3 = await run_scan(state, test_config, api_client=FakeAPI(items), telegram_client=tg)
    assert r3.new_found == 1
    assert r3.notifications_failed == 1
    assert r3.notifications_pending == 1

    # Force retry due immediately and re-run -> delivers cleanly without duplicating
    state["pending_notifications"][0]["next_retry_at"] = "2020-01-01T00:00:00Z"
    r4 = await run_scan(state, test_config, api_client=FakeAPI(items), telegram_client=tg)
    assert r4.notifications_sent == 1
    assert r4.notifications_pending == 0
    assert "NEW VTU INTERNSHIP" in tg.sent[-1]["text"]

    # 4. Scrutiny clears on ID 2 -> triggers REOPENED notification
    items[1] = _listing(2, "2-ai", "AI Engineer Intern", under_scrutiny=False)
    r5 = await run_scan(state, test_config, api_client=FakeAPI(items), telegram_client=tg)
    assert r5.reopened_found == 1
    assert r5.notifications_sent == 1
    assert "REOPENED" in tg.sent[-1]["text"]

    # 5. Subsequent scan emits zero duplicates
    r6 = await run_scan(state, test_config, api_client=FakeAPI(items), telegram_client=tg)
    assert r6.notifications_sent == 0
    assert len(tg.sent) == 3
