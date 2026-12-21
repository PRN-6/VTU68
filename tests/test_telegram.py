from __future__ import annotations

from zoneinfo import ZoneInfo

import httpx
import respx

from vtu68.security import redact_text
from vtu68.telegram import TelegramClient, format_internship_notification


def test_format_template_escaping_and_verified_buttons() -> None:
    rec = {
        "company_name": "Alpha & <Beta>",
        "role": "Software Development Intern",
        "internship_type": "Free",
        "internship_mode": "Remote",
        "duration_display": "3 months",
        "stipend": None,
        "is_job_offer": False,
        "deadline": "2026-12-31",
        "required_skills": ["React", "Python", "Node.js"],
        "profile_match_score": 95,
        "application_status": "Unverified",
        "application_url": "https://vtu.internyet.in/dashboard/student/apply-to-internship/1-alpha",
        "details_url": "https://vtu.internyet.in/internships/1-alpha",
        "company_website": "javascript:alert(1)",
        "apply_url_verified": True,
    }
    text, buttons = format_internship_notification(
        rec,
        event_type="new",
        tz=ZoneInfo("Asia/Kolkata"),
        detected_iso="2026-12-21T14:00:00Z",
    )
    assert "🚨 NEW VTU INTERNSHIP" in text
    assert "Alpha &amp; &lt;Beta&gt;" in text
    assert "21/12/2026 19:30 IST" in text
    assert "31/12/2026" in text
    assert "95%" in text
    # Invalid javascript: website must be dropped
    assert [b["text"] for b in buttons] == ["Apply Now", "View Details"]


@respx.mock
async def test_telegram_client_redacts_secrets_and_parses_429() -> None:
    token = "999999:SECRET_BOT_KEY"
    chat_id = "777666555"
    respx.post(f"https://api.telegram.org/bot{token}/sendMessage").mock(
        side_effect=[
            httpx.Response(429, json={"ok": False, "description": f"Too Many Requests {token}", "parameters": {"retry_after": 12}}),
            httpx.Response(200, json={"ok": True, "result": {"message_id": 101}}),
        ]
    )
    client = TelegramClient(token, chat_id=chat_id)
    r1 = await client.send_message(chat_id=chat_id, text="hello")
    assert r1.ok is False
    assert r1.retry_after_seconds == 12.0
    assert token not in (r1.error or "")

    r2 = await client.send_message(chat_id=chat_id, text="hello")
    assert r2.ok is True
    assert r2.message_id == 101
    assert "[REDACTED]" in redact_text(f"https://api.telegram.org/bot{token}/sendMessage", [token])
