"""Telegram Bot API formatting, inline buttons, and resilient async sending."""

from __future__ import annotations

import html
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterable
from zoneinfo import ZoneInfo

import httpx

from vtu68.parser import format_amount_string, parse_numeric_amount
from vtu68.security import redact_text, validate_http_url

logger = logging.getLogger(__name__)

EVENT_HEADERS = {
    "new": "🚨 NEW VTU INTERNSHIP",
    "became_free_remote": "🔄 VTU INTERNSHIP NOW FREE &amp; REMOTE",
    "reopened": "🟢 VTU INTERNSHIP REOPENED",
    "updated": "✏️ VTU INTERNSHIP UPDATED",
}


def _fmt_iso_local(iso_str: str | None, tz: ZoneInfo) -> str:
    if not iso_str:
        return "Unknown"
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        local = dt.astimezone(tz)
        label = "IST" if tz.key == "Asia/Kolkata" else (local.tzname() or tz.key)
        return f"{local.strftime('%d/%m/%Y %H:%M')} {label}"
    except ValueError:
        return "Unknown"


def _fmt_deadline_ddmmyyyy(iso_date: str | None) -> str:
    if not iso_date:
        return "Not specified"
    parts = str(iso_date)[:10].split("-")
    if len(parts) == 3:
        return f"{parts[2]}/{parts[1]}/{parts[0]}"
    return str(iso_date)


def _fmt_fee(record: dict[str, Any]) -> str:
    itype = str(record.get("internship_type") or "")
    fee = record.get("fee")
    fee_num = parse_numeric_amount(fee)
    if itype.lower() == "free" and (fee_num is None or fee_num == 0):
        return "Free"
    if fee:
        formatted = format_amount_string(fee)
        if formatted:
            return formatted
    if itype.lower() == "stipend" and (fee_num is None or fee_num == 0):
        return "Free"
    return itype or "Not specified"


def _fmt_stipend(record: dict[str, Any]) -> str:
    stipend = record.get("stipend")
    if not stipend:
        return "Not specified"
    formatted = format_amount_string(stipend)
    if not formatted:
        return "Not specified"
    return formatted if "month" in formatted.lower() else f"{formatted}/month"


def _fmt_job_offer(record: dict[str, Any]) -> str:
    if not record.get("is_job_offer"):
        return "Not specified"
    pkg = record.get("job_offer_package")
    if pkg:
        formatted = format_amount_string(pkg)
        return f"Yes ({formatted}/yr)" if formatted else f"Yes ({pkg})"
    return "Yes"


def _fmt_skills(record: dict[str, Any]) -> str:
    skills = record.get("required_skills") or record.get("matched_skills") or []
    clean = [str(s).strip() for s in skills if str(s).strip()][:8]
    return ", ".join(clean) if clean else "Not specified"


def build_inline_buttons(record: dict[str, Any]) -> list[dict[str, str]]:
    buttons: list[dict[str, str]] = []
    app_status = str(record.get("application_status") or "Unverified")
    if (
        record.get("apply_url_verified")
        and app_status not in {"Closed", "Expired", "Restricted (Under Scrutiny)", "Applications Disabled"}
    ):
        apply_url = validate_http_url(record.get("application_url"))
        if apply_url:
            buttons.append({"text": "Apply Now", "url": apply_url})

    website = validate_http_url(record.get("company_website"))
    if website:
        buttons.append({"text": "Company Website", "url": website})

    details = validate_http_url(record.get("details_url"))
    if details:
        buttons.append({"text": "View Details", "url": details})

    return buttons


def format_internship_notification(
    record: dict[str, Any],
    *,
    event_type: str = "new",
    tz: ZoneInfo | None = None,
    change_summary: str | None = None,
    detected_iso: str | None = None,
) -> tuple[str, list[dict[str, str]]]:
    zone = tz or ZoneInfo("Asia/Kolkata")
    header = EVENT_HEADERS.get(event_type, EVENT_HEADERS["new"])
    detected = _fmt_iso_local(detected_iso or record.get("last_updated_at") or record.get("first_discovered_at"), zone)

    lines = [
        header,
        "",
        f"🏢 <b>Company:</b> {html.escape(str(record.get('company_name') or 'Unknown'))}",
        f"💼 <b>Role:</b> {html.escape(str(record.get('role') or 'Untitled'))}",
        f"🏠 <b>Mode:</b> {html.escape(str(record.get('internship_mode') or 'Not specified'))}",
        f"💰 <b>Fee:</b> {html.escape(_fmt_fee(record))}",
        f"📅 <b>Duration:</b> {html.escape(str(record.get('duration_display') or 'Not specified'))}",
        f"💵 <b>Stipend:</b> {html.escape(_fmt_stipend(record))}",
        f"🎯 <b>Job Offer:</b> {html.escape(_fmt_job_offer(record))}",
        f"⏳ <b>Deadline:</b> {html.escape(_fmt_deadline_ddmmyyyy(record.get('deadline')))}",
        f"🛠 <b>Skills:</b> {html.escape(_fmt_skills(record))}",
        f"📊 <b>Profile Match:</b> {int(record.get('profile_match_score') or 0)}%",
        f"📌 <b>Application Status:</b> {html.escape(str(record.get('application_status') or 'Unverified'))}",
    ]
    if change_summary:
        lines.append(f"📝 <b>Change:</b> {html.escape(change_summary)}")
    lines.extend(["", f"🕒 <b>Detected:</b> {html.escape(detected)}"])
    return "\n".join(lines), build_inline_buttons(record)


def format_baseline_summary(
    *,
    total_saved: int,
    active_free_remote: int,
    matching_total: int,
    open_matching: int,
    under_scrutiny_matching: int,
    top_matches: Iterable[dict[str, Any]],
    tz: ZoneInfo | None = None,
    detected_iso: str | None = None,
) -> tuple[str, list[dict[str, str]]]:
    zone = tz or ZoneInfo("Asia/Kolkata")
    lines = [
        "📡 <b>VTU68 — BASELINE SCAN COMPLETE</b>",
        "",
        f"Saved <b>{total_saved}</b> existing listings without flooding alerts.",
        f"• Active Free + Remote: <b>{active_free_remote}</b>",
        f"• Matching IT/Software roles: <b>{matching_total}</b>",
        f"• Open (not under scrutiny): <b>{open_matching}</b>",
        f"• Under scrutiny (watched for reopening): <b>{under_scrutiny_matching}</b>",
    ]
    top_list = list(top_matches)[:5]
    if top_list:
        lines.extend(["", "<b>Top Current Matches:</b>"])
        for idx, rec in enumerate(top_list, start=1):
            flag = " [Under Scrutiny]" if rec.get("company_under_scrutiny") else ""
            lines.append(
                f"{idx}. <b>{int(rec.get('profile_match_score') or 0)}%</b> — "
                f"{html.escape(str(rec.get('role')))} @ {html.escape(str(rec.get('company_name')))}{html.escape(flag)}"
            )
    lines.extend(
        [
            "",
            "Future GitHub Actions runs will notify you immediately for new matching listings, Free+Remote transitions, and reopened applications.",
            f"🕒 <b>Completed:</b> {html.escape(_fmt_iso_local(detected_iso, zone))}",
        ]
    )
    return "\n".join(lines), [{"text": "Open VTU Portal", "url": "https://vtu.internyet.in/internships"}]


def buttons_to_reply_markup(buttons: list[dict[str, str]]) -> dict[str, object] | None:
    valid = [
        {"text": b["text"], "url": url}
        for b in buttons
        if b.get("text") and (url := validate_http_url(b.get("url")))
    ]
    if not valid:
        return None
    return {"inline_keyboard": [valid[i : i + 2] for i in range(0, len(valid), 2)]}


@dataclass(slots=True)
class TelegramSendResult:
    ok: bool
    message_id: int | None = None
    error: str | None = None
    retry_after_seconds: float | None = None
    permanent: bool = False


class TelegramClient:
    def __init__(
        self,
        bot_token: str,
        *,
        chat_id: str = "",
        timeout_seconds: float = 15.0,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._bot_token = bot_token.strip()
        self._chat_id = chat_id.strip()
        self._timeout = timeout_seconds
        self._external_client = http_client
        self._base_url = f"https://api.telegram.org/bot{self._bot_token}"

    def _safe(self, msg: str) -> str:
        secrets = [s for s in (self._bot_token, self._chat_id) if len(s) >= 5]
        return redact_text(msg, secrets)

    async def send_message(
        self,
        *,
        chat_id: str,
        text: str,
        buttons: list[dict[str, str]] | None = None,
        parse_mode: str = "HTML",
    ) -> TelegramSendResult:
        if not self._bot_token or not chat_id.strip():
            return TelegramSendResult(ok=False, error="Telegram credentials not configured", permanent=True)

        payload: dict[str, Any] = {
            "chat_id": chat_id.strip(),
            "text": text,
            "parse_mode": parse_mode,
            "disable_web_page_preview": True,
        }
        markup = buttons_to_reply_markup(buttons or [])
        if markup:
            payload["reply_markup"] = markup

        url = f"{self._base_url}/sendMessage"
        try:
            if self._external_client is not None:
                resp = await self._external_client.post(url, json=payload)
            else:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    resp = await client.post(url, json=payload)
            try:
                body = resp.json()
            except ValueError:
                body = {"ok": False, "description": f"Non-JSON response (HTTP {resp.status_code})"}
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            return TelegramSendResult(ok=False, error=self._safe(f"Network error: {exc.__class__.__name__}"))
        except Exception as exc:
            return TelegramSendResult(ok=False, error=self._safe(f"Unexpected error: {exc.__class__.__name__}"))

        if resp.status_code == 200 and body.get("ok"):
            mid = (body.get("result") or {}).get("message_id")
            return TelegramSendResult(ok=True, message_id=int(mid) if mid is not None else None)

        desc = self._safe(str(body.get("description") or f"HTTP {resp.status_code}"))
        if resp.status_code == 429:
            ra = (body.get("parameters") or {}).get("retry_after")
            try:
                retry_after = float(ra) if ra is not None else 30.0
            except (TypeError, ValueError):
                retry_after = 30.0
            return TelegramSendResult(ok=False, error=f"Telegram 429: {desc}", retry_after_seconds=retry_after)

        permanent = resp.status_code in {400, 401, 403, 404} and "retry" not in desc.lower()
        return TelegramSendResult(ok=False, error=f"Telegram error ({resp.status_code}): {desc}", permanent=permanent)
