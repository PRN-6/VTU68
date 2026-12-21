"""Core JSON-backed monitoring engine: baseline summary, diff/reopen detection, dedupe, and retries."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any

from vtu68.config import Config
from vtu68.filters import evaluate_filters
from vtu68.matcher import score_internship
from vtu68.parser import ParsedInternship, parse_api_internship
from vtu68.scraper import PortalScraperError, RateLimitedError, VTUApiClient
from vtu68.security import redact_text
from vtu68.storage import parse_iso_utc, utc_now_iso
from vtu68.telegram import (
    TelegramClient,
    format_baseline_summary,
    format_internship_notification,
)

logger = logging.getLogger(__name__)

RETRY_BACKOFF_MINUTES = (5, 15, 30, 60, 180)
MAX_NOTIFICATION_ATTEMPTS = 5


@dataclass(slots=True)
class ScanResult:
    status: str  # "success" | "partial" | "error"
    is_baseline: bool
    dry_run: bool
    total_fetched: int = 0
    new_found: int = 0
    updated_found: int = 0
    reopened_found: int = 0
    transitioned_found: int = 0
    matching_count: int = 0
    open_matching_count: int = 0
    under_scrutiny_matching_count: int = 0
    notifications_sent: int = 0
    notifications_failed: int = 0
    notifications_pending: int = 0
    api_requests: int = 0
    rate_limit_remaining: int | None = None
    duration_ms: int = 0
    error_message: str | None = None


def _parsed_to_record(
    parsed: ParsedInternship,
    *,
    existing: dict[str, Any] | None,
    now_iso: str,
    is_baseline: bool,
) -> dict[str, Any]:
    prev = existing or {}
    preserve_detail = bool(prev.get("has_detail") and not parsed.has_detail)

    description = parsed.description
    if preserve_detail and len(str(prev.get("description") or "")) > len(description):
        description = str(prev.get("description") or "")

    return {
        "internship_id": parsed.internship_id,
        "slug": parsed.slug,
        "company_name": parsed.company_name,
        "company_slug": parsed.company_slug,
        "role": parsed.role,
        "description": description,
        "content_excerpt": str(prev.get("content_excerpt") or "") if preserve_detail else parsed.content_text[:2000],
        "required_skills": list(prev.get("required_skills") or []) if preserve_detail else parsed.required_skills,
        "tags": list(prev.get("tags") or []) if preserve_detail else parsed.tags,
        "categories": list(prev.get("categories") or []) if preserve_detail else parsed.categories,
        "internship_type": parsed.internship_type,
        "fee": parsed.fee,
        "internship_mode": parsed.internship_mode,
        "duration_raw": parsed.duration_raw,
        "duration_display": parsed.duration_display,
        "stipend": parsed.stipend,
        "is_job_offer": parsed.is_job_offer,
        "job_offer_package": parsed.job_offer_package,
        "total_positions": parsed.total_positions,
        "deadline": parsed.deadline.isoformat() if parsed.deadline else None,
        "application_url": parsed.application_url,
        "details_url": parsed.details_url,
        "company_website": prev.get("company_website") if (preserve_detail and not parsed.company_website) else parsed.company_website,
        "company_profile_url": parsed.company_profile_url,
        "apply_url_verified": parsed.apply_url_verified,
        "is_closed_or_removed": bool(prev.get("is_closed_or_removed")) if preserve_detail else parsed.is_closed_or_removed,
        "is_application_enabled": prev.get("is_application_enabled") if preserve_detail else parsed.is_application_enabled,
        "company_application_enabled": parsed.company_application_enabled,
        "company_under_scrutiny": parsed.company_under_scrutiny,
        "company_status_value": parsed.company_status_value,
        "company_status_label": parsed.company_status_label,
        "application_status": parsed.application_status,
        "has_detail": bool(prev.get("has_detail") or parsed.has_detail),
        "content_hash": prev.get("content_hash") if preserve_detail else parsed.content_hash,
        "first_discovered_at": prev.get("first_discovered_at") or now_iso,
        "last_updated_at": prev.get("last_updated_at") or now_iso,
        "last_seen_at": now_iso,
        "detail_fetched_at": now_iso if parsed.has_detail else prev.get("detail_fetched_at"),
        "is_new": bool(prev.get("is_new", False)) if existing is not None else (not is_baseline),
        "notification_status": str(prev.get("notification_status") or ("baseline" if is_baseline else "skipped")),
        "last_notified_event": prev.get("last_notified_event"),
        "changes": list(prev.get("changes") or []),
    }


def _record_to_parsed(record: dict[str, Any], *, portal_origin: str, today: date) -> ParsedInternship:
    dl_raw = record.get("deadline")
    dl: date | None = None
    if dl_raw:
        try:
            dl = date.fromisoformat(str(dl_raw)[:10])
        except ValueError:
            dl = None
    return ParsedInternship(
        internship_id=int(record["internship_id"]),
        slug=str(record["slug"]),
        company_name=str(record["company_name"]),
        company_slug=record.get("company_slug"),
        role=str(record["role"]),
        description=str(record.get("description") or ""),
        content_text=str(record.get("content_excerpt") or ""),
        required_skills=list(record.get("required_skills") or []),
        tags=list(record.get("tags") or []),
        categories=list(record.get("categories") or []),
        internship_type=str(record.get("internship_type") or ""),
        fee=record.get("fee"),
        internship_mode=str(record.get("internship_mode") or ""),
        duration_raw=record.get("duration_raw"),
        duration_display=str(record.get("duration_display") or "Not specified"),
        stipend=record.get("stipend"),
        is_job_offer=bool(record.get("is_job_offer")),
        job_offer_package=record.get("job_offer_package"),
        total_positions=record.get("total_positions"),
        deadline=dl,
        deadline_raw=dl_raw,
        application_url=record.get("application_url"),
        details_url=str(record.get("details_url") or f"{portal_origin}/internships/{record['slug']}"),
        company_website=record.get("company_website"),
        company_profile_url=record.get("company_profile_url"),
        apply_url_verified=bool(record.get("apply_url_verified")),
        is_closed_or_removed=bool(record.get("is_closed_or_removed")),
        is_application_enabled=record.get("is_application_enabled"),
        company_application_enabled=record.get("company_application_enabled"),
        company_under_scrutiny=bool(record.get("company_under_scrutiny")),
        company_status_value=record.get("company_status_value"),
        company_status_label=record.get("company_status_label"),
        application_status=str(record.get("application_status") or "Unverified"),
        has_detail=bool(record.get("has_detail")),
        content_hash=str(record.get("content_hash") or ""),
    )


def _evaluate_and_score_record(record: dict[str, Any], config: Config, today: date) -> None:
    parsed = _record_to_parsed(record, portal_origin=config.vtu_origin_url, today=today)
    fres = evaluate_filters(
        parsed,
        today=today,
        include_stipend_free=config.include_stipend_free,
        excluded_keywords=config.excluded_keywords,
    )
    mres = score_internship(
        parsed,
        mca_eligibility=fres.mca_eligibility,
        is_relevant_it=fres.is_relevant_it,
        extra_preferred_keywords=config.extra_preferred_keywords,
    )
    record["mca_eligibility"] = fres.mca_eligibility
    record["is_relevant_it"] = fres.is_relevant_it
    record["matches_filters"] = fres.matches
    record["filter_reasons"] = fres.reasons
    record["profile_match_score"] = mres.score
    record["matched_skills"] = mres.matched_skills
    record["matched_roles"] = mres.matched_roles
    record["score_breakdown"] = mres.breakdown

    status_low = str(record.get("company_status_label") or "").strip().lower()
    dl_raw = record.get("deadline")
    dl = date.fromisoformat(str(dl_raw)[:10]) if dl_raw else None
    if record.get("is_closed_or_removed") or status_low in {"closed", "removed", "suspended"}:
        record["application_status"] = "Closed"
    elif dl is not None and dl < today:
        record["application_status"] = "Expired"
    elif record.get("company_under_scrutiny"):
        record["application_status"] = "Restricted (Under Scrutiny)"
    elif record.get("is_application_enabled") is False or record.get("company_application_enabled") is False:
        record["application_status"] = "Applications Disabled"
    else:
        record["application_status"] = "Unverified"

    record["apply_url_verified"] = bool(
        record.get("application_url")
        and record["application_status"]
        not in {"Closed", "Expired", "Restricted (Under Scrutiny)", "Applications Disabled"}
    )


def _detect_changes(old: dict[str, Any], new: dict[str, Any], today: date) -> tuple[bool, bool, bool, list[str], dict[str, Any]]:
    was_free_remote = (
        str(old.get("internship_type") or "").lower() == "free"
        and str(old.get("internship_mode") or "").lower() == "remote"
    )
    is_free_remote = (
        str(new.get("internship_type") or "").lower() == "free"
        and str(new.get("internship_mode") or "").lower() == "remote"
    )
    became_free_remote = (not was_free_remote) and is_free_remote

    reopened_reasons: list[str] = []
    if old.get("company_under_scrutiny") and not new.get("company_under_scrutiny"):
        reopened_reasons.append("Company cleared university scrutiny")
    if old.get("is_closed_or_removed") and not new.get("is_closed_or_removed"):
        reopened_reasons.append("Listing reopened (no longer closed/removed)")
    if old.get("is_application_enabled") is False and new.get("is_application_enabled") is True:
        reopened_reasons.append("Listing applications enabled")
    if old.get("company_application_enabled") is False and new.get("company_application_enabled") is True:
        reopened_reasons.append("Company applications enabled")
    old_dl = old.get("deadline")
    new_dl = new.get("deadline")
    if old_dl and new_dl:
        try:
            if date.fromisoformat(str(old_dl)[:10]) < today <= date.fromisoformat(str(new_dl)[:10]):
                reopened_reasons.append(f"Deadline extended to {new_dl}")
        except ValueError:
            pass

    changed: dict[str, Any] = {}
    for field in (
        "role",
        "internship_type",
        "fee",
        "internship_mode",
        "duration_display",
        "stipend",
        "is_job_offer",
        "job_offer_package",
        "deadline",
        "total_positions",
        "application_status",
    ):
        if old.get(field) != new.get(field):
            changed[field] = {"before": old.get(field), "after": new.get(field)}

    old_skills = sorted(s.lower() for s in (old.get("required_skills") or []))
    new_skills = sorted(s.lower() for s in (new.get("required_skills") or []))
    if new_skills and old_skills != new_skills:
        changed["required_skills"] = {"before": old.get("required_skills"), "after": new.get("required_skills")}

    return became_free_remote, bool(reopened_reasons), bool(changed), reopened_reasons, changed


def _should_notify(record: dict[str, Any], config: Config) -> bool:
    if not record.get("matches_filters"):
        return False
    if int(record.get("profile_match_score") or 0) < config.min_match_score:
        return False
    if record.get("application_status") in {"Closed", "Expired", "Applications Disabled"}:
        return False
    if record.get("company_under_scrutiny") and not config.notify_under_scrutiny:
        return False
    return True


def _enqueue_notification(
    state: dict[str, Any],
    *,
    dedupe_key: str,
    internship_id: int | None,
    event_type: str,
    text: str,
    buttons: list[dict[str, str]],
    now_iso: str,
) -> bool:
    if dedupe_key in state["sent_notifications"]:
        return False
    if any(p.get("dedupe_key") == dedupe_key for p in state["pending_notifications"]):
        return False
    state["pending_notifications"].append(
        {
            "dedupe_key": dedupe_key,
            "internship_id": internship_id,
            "event_type": event_type,
            "text": text,
            "buttons": buttons,
            "attempts": 0,
            "max_attempts": MAX_NOTIFICATION_ATTEMPTS,
            "next_retry_at": now_iso,
            "last_error": None,
            "created_at": now_iso,
        }
    )
    if internship_id is not None and str(internship_id) in state["internships"]:
        state["internships"][str(internship_id)]["notification_status"] = "pending"
    return True


def _record_error(state: dict[str, Any], config: Config, source: str, message: str) -> None:
    safe_msg = redact_text(message, config.secrets_to_redact())[:500]
    now_iso = utc_now_iso()
    state["last_error_at"] = now_iso
    state["error_history"].append({"timestamp": now_iso, "source": source, "message": safe_msg})


def _recompute_meta(state: dict[str, Any], today: date) -> dict[str, int]:
    all_recs = list(state["internships"].values())
    matching = [r for r in all_recs if r.get("matches_filters")]
    open_matching = [r for r in matching if not r.get("company_under_scrutiny")]
    scrut_matching = [r for r in matching if r.get("company_under_scrutiny")]
    active_fr = 0
    expired = 0
    for r in all_recs:
        dl_raw = r.get("deadline")
        is_expired = False
        if dl_raw:
            try:
                is_expired = date.fromisoformat(str(dl_raw)[:10]) < today
            except ValueError:
                pass
        if is_expired:
            expired += 1
        elif (
            str(r.get("internship_type") or "").lower() == "free"
            and str(r.get("internship_mode") or "").lower() == "remote"
            and not r.get("is_closed_or_removed")
        ):
            active_fr += 1

    pending = len(state["pending_notifications"])
    failed = sum(1 for r in all_recs if r.get("notification_status") == "failed")
    meta = {
        "total_discovered": len(all_recs),
        "active_free_remote_count": active_fr,
        "matching_count": len(matching),
        "open_matching_count": len(open_matching),
        "under_scrutiny_matching_count": len(scrut_matching),
        "new_count": sum(1 for r in all_recs if r.get("is_new")),
        "expired_count": expired,
        "notifications_sent_total": len(state["sent_notifications"]),
        "notifications_pending_count": pending,
        "notifications_failed_count": failed,
    }
    state["meta"] = meta
    return meta


async def _flush_pending_notifications(
    state: dict[str, Any],
    config: Config,
    tg_client: TelegramClient,
) -> tuple[int, int]:
    if not config.telegram_configured:
        return 0, 0

    now_dt = datetime.now(timezone.utc)
    sent = 0
    failed = 0
    remaining: list[dict[str, Any]] = []
    throttled = False

    for item in state["pending_notifications"]:
        dedupe_key = str(item["dedupe_key"])
        if dedupe_key in state["sent_notifications"]:
            continue

        if throttled:
            remaining.append(item)
            continue

        due_dt = parse_iso_utc(item.get("next_retry_at"))
        if due_dt is not None and due_dt > now_dt:
            remaining.append(item)
            continue

        item["attempts"] = int(item.get("attempts") or 0) + 1
        result = await tg_client.send_message(
            chat_id=config.telegram_chat_id,
            text=str(item["text"]),
            buttons=list(item.get("buttons") or []),
        )
        iid = item.get("internship_id")
        rec = state["internships"].get(str(iid)) if iid is not None else None

        if result.ok:
            sent_iso = utc_now_iso()
            state["sent_notifications"][dedupe_key] = {
                "event_type": item.get("event_type"),
                "internship_id": iid,
                "sent_at": sent_iso,
            }
            if rec is not None:
                rec["notification_status"] = "sent"
                rec["last_notified_event"] = item.get("event_type")
            sent += 1
        else:
            failed += 1
            safe_err = redact_text(result.error or "Unknown Telegram error", config.secrets_to_redact())[:400]
            item["last_error"] = safe_err
            max_attempts = int(item.get("max_attempts") or MAX_NOTIFICATION_ATTEMPTS)
            if result.permanent or item["attempts"] >= max_attempts:
                if rec is not None:
                    rec["notification_status"] = "failed"
                _record_error(state, config, "telegram", f"Permanent alert failure ({item.get('event_type')}): {safe_err}")
            else:
                if result.retry_after_seconds is not None:
                    wait_sec = max(5.0, float(result.retry_after_seconds))
                    throttled = True
                else:
                    idx = max(0, min(item["attempts"] - 1, len(RETRY_BACKOFF_MINUTES) - 1))
                    wait_sec = float(RETRY_BACKOFF_MINUTES[idx] * 60)
                item["next_retry_at"] = (
                    datetime.now(timezone.utc) + timedelta(seconds=wait_sec)
                ).replace(microsecond=0).isoformat().replace("+00:00", "Z")
                remaining.append(item)
                logger.warning("Telegram send attempt %d failed; retrying after %.0fs: %s", item["attempts"], wait_sec, safe_err)

    state["pending_notifications"] = remaining
    return sent, failed


async def _maybe_send_error_alert(
    state: dict[str, Any],
    config: Config,
    tg_client: TelegramClient,
    error_message: str,
) -> None:
    if not config.notify_on_error or not config.telegram_configured:
        return
    last_alert = parse_iso_utc(state.get("last_error_alert_at"))
    now_dt = datetime.now(timezone.utc)
    if last_alert is not None:
        elapsed_min = (now_dt - last_alert).total_seconds() / 60.0
        if elapsed_min < config.error_alert_cooldown_minutes:
            return
    safe_msg = redact_text(error_message, config.secrets_to_redact())[:350]
    res = await tg_client.send_message(
        chat_id=config.telegram_chat_id,
        text=(
            "⚠️ <b>VTU68 Monitor Error</b>\n\n"
            f"A scheduled scan encountered an error:\n<code>{safe_msg}</code>\n\n"
            "Further error alerts are muted for "
            f"{config.error_alert_cooldown_minutes} min to avoid spam."
        ),
    )
    if res.ok:
        state["last_error_alert_at"] = utc_now_iso()


async def run_scan(
    state: dict[str, Any],
    config: Config,
    *,
    trigger: str = "scheduled",
    dry_run: bool = False,
    api_client: VTUApiClient | None = None,
    telegram_client: TelegramClient | None = None,
) -> ScanResult:
    started = time.monotonic()
    now_utc = datetime.now(timezone.utc)
    now_iso = now_utc.replace(microsecond=0).isoformat().replace("+00:00", "Z")
    today_ist = now_utc.astimezone(config.tzinfo).date()

    is_baseline = (not state.get("baseline_completed")) and (len(state["internships"]) == 0)
    tg = telegram_client or TelegramClient(
        config.telegram_bot_token,
        chat_id=config.telegram_chat_id,
    )

    owns_client = api_client is None
    client = api_client or VTUApiClient(
        api_base_url=config.vtu_api_base_url,
        portal_origin=config.vtu_origin_url,
        timeout_seconds=config.http_timeout_seconds,
        request_delay_seconds=config.request_delay_seconds,
        max_retries=config.max_retries,
    )

    new_count = 0
    updated_count = 0
    reopened_count = 0
    transitioned_count = 0
    detail_errors = 0

    try:
        async with client if owns_client else _AsyncNoop(client) as api:
            raw_items: dict[int, dict[str, Any]] = {}
            for item in await api.fetch_all_listings(internship_type="Free", internship_mode="Remote", sort_by="latest"):
                if item.get("id") is not None:
                    raw_items[int(item["id"])] = item

            if config.include_stipend_free:
                for item in await api.fetch_all_listings(internship_type="Stipend", internship_mode="Remote", sort_by="latest"):
                    if item.get("id") is not None:
                        raw_items[int(item["id"])] = item

            for iid, raw_summary in raw_items.items():
                key = str(iid)
                summary_parsed = parse_api_internship(
                    raw_summary,
                    portal_origin=config.vtu_origin_url,
                    today=today_ist,
                    is_detail=False,
                )
                existing = state["internships"].get(key)
                is_active = summary_parsed.deadline is None or summary_parsed.deadline >= today_ist

                if existing is None:
                    final_parsed = summary_parsed
                    if is_active:
                        try:
                            det = await api.fetch_internship_detail(summary_parsed.slug)
                            final_parsed = parse_api_internship(
                                det,
                                portal_origin=config.vtu_origin_url,
                                today=today_ist,
                                is_detail=True,
                            )
                        except RateLimitedError:
                            raise
                        except PortalScraperError as exc:
                            detail_errors += 1
                            logger.warning("Detail fetch failed for %s: %s", summary_parsed.slug, exc)

                    record = _parsed_to_record(final_parsed, existing=None, now_iso=now_iso, is_baseline=is_baseline)
                    _evaluate_and_score_record(record, config, today_ist)
                    state["internships"][key] = record

                    if not is_baseline:
                        new_count += 1
                        record["changes"].append(
                            {
                                "event_type": "new",
                                "summary": f"Newly discovered (match {record['profile_match_score']}%)",
                                "detected_at": now_iso,
                            }
                        )
                        if not dry_run and _should_notify(record, config):
                            text, buttons = format_internship_notification(
                                record, event_type="new", tz=config.tzinfo, detected_iso=now_iso
                            )
                            _enqueue_notification(
                                state,
                                dedupe_key=f"new:{iid}",
                                internship_id=iid,
                                event_type="new",
                                text=text,
                                buttons=buttons,
                                now_iso=now_iso,
                            )
                else:
                    old_copy = dict(existing)
                    summary_changed = any(
                        [
                            existing.get("role") != summary_parsed.role,
                            existing.get("internship_type") != summary_parsed.internship_type,
                            existing.get("internship_mode") != summary_parsed.internship_mode,
                            existing.get("fee") != summary_parsed.fee,
                            existing.get("stipend") != summary_parsed.stipend,
                            existing.get("deadline") != (summary_parsed.deadline.isoformat() if summary_parsed.deadline else None),
                            existing.get("duration_display") != summary_parsed.duration_display,
                            bool(existing.get("is_job_offer")) != summary_parsed.is_job_offer,
                            existing.get("job_offer_package") != summary_parsed.job_offer_package,
                            existing.get("total_positions") != summary_parsed.total_positions,
                            bool(existing.get("company_under_scrutiny")) != summary_parsed.company_under_scrutiny,
                            existing.get("company_application_enabled") != summary_parsed.company_application_enabled,
                            existing.get("company_status_label") != summary_parsed.company_status_label,
                        ]
                    )
                    final_parsed = summary_parsed
                    if is_active and (summary_changed or not existing.get("has_detail")):
                        try:
                            det = await api.fetch_internship_detail(summary_parsed.slug)
                            final_parsed = parse_api_internship(
                                det,
                                portal_origin=config.vtu_origin_url,
                                today=today_ist,
                                is_detail=True,
                            )
                        except RateLimitedError:
                            raise
                        except PortalScraperError as exc:
                            detail_errors += 1
                            logger.warning("Detail refresh failed for %s: %s", summary_parsed.slug, exc)

                    record = _parsed_to_record(final_parsed, existing=existing, now_iso=now_iso, is_baseline=is_baseline)
                    _evaluate_and_score_record(record, config, today_ist)
                    state["internships"][key] = record

                    became_fr, reopened, meaningful, reopen_reasons, changed_fields = _detect_changes(old_copy, record, today_ist)
                    if became_fr or reopened or meaningful:
                        record["last_updated_at"] = now_iso

                    if became_fr:
                        transitioned_count += 1
                        summary_txt = "Transitioned to Free & Remote"
                        record["changes"].append({"event_type": "became_free_remote", "summary": summary_txt, "detected_at": now_iso})
                        if not is_baseline and not dry_run and _should_notify(record, config):
                            text, buttons = format_internship_notification(
                                record, event_type="became_free_remote", tz=config.tzinfo, change_summary=summary_txt, detected_iso=now_iso
                            )
                            _enqueue_notification(
                                state,
                                dedupe_key=f"became_free_remote:{iid}:{str(record['content_hash'])[:12]}",
                                internship_id=iid,
                                event_type="became_free_remote",
                                text=text,
                                buttons=buttons,
                                now_iso=now_iso,
                            )
                    elif reopened:
                        reopened_count += 1
                        summary_txt = "; ".join(reopen_reasons)
                        record["changes"].append({"event_type": "reopened", "summary": summary_txt, "detected_at": now_iso})
                        if not is_baseline and not dry_run and _should_notify(record, config):
                            text, buttons = format_internship_notification(
                                record, event_type="reopened", tz=config.tzinfo, change_summary=summary_txt, detected_iso=now_iso
                            )
                            _enqueue_notification(
                                state,
                                dedupe_key=f"reopened:{iid}:{str(record['content_hash'])[:12]}",
                                internship_id=iid,
                                event_type="reopened",
                                text=text,
                                buttons=buttons,
                                now_iso=now_iso,
                            )
                    elif meaningful:
                        updated_count += 1
                        summary_txt = "Updated: " + ", ".join(sorted(changed_fields.keys()))
                        record["changes"].append({"event_type": "updated", "summary": summary_txt, "detected_at": now_iso})
                        if not is_baseline and not dry_run and config.notify_on_meaningful_update and _should_notify(record, config):
                            text, buttons = format_internship_notification(
                                record, event_type="updated", tz=config.tzinfo, change_summary=summary_txt, detected_iso=now_iso
                            )
                            _enqueue_notification(
                                state,
                                dedupe_key=f"updated:{iid}:{str(record['content_hash'])[:12]}",
                                internship_id=iid,
                                event_type="updated",
                                text=text,
                                buttons=buttons,
                                now_iso=now_iso,
                            )

            # Rotate detail checks for stale active IT listings (catches detail-only flag flips)
            if not is_baseline and config.detail_refresh_batch_size > 0:
                candidates: list[dict[str, Any]] = []
                for key, rec in state["internships"].items():
                    if int(key) not in raw_items or not rec.get("is_relevant_it"):
                        continue
                    dl_raw = rec.get("deadline")
                    if dl_raw:
                        try:
                            if date.fromisoformat(str(dl_raw)[:10]) < today_ist:
                                continue
                        except ValueError:
                            pass
                    fetched = parse_iso_utc(rec.get("detail_fetched_at"))
                    if fetched is None or (now_utc - fetched).total_seconds() >= 1800:
                        candidates.append(rec)

                candidates.sort(key=lambda r: str(r.get("detail_fetched_at") or ""))
                for rec in candidates[: config.detail_refresh_batch_size]:
                    old_copy = dict(rec)
                    try:
                        det = await api.fetch_internship_detail(str(rec["slug"]))
                        det_parsed = parse_api_internship(
                            det,
                            portal_origin=config.vtu_origin_url,
                            today=today_ist,
                            is_detail=True,
                        )
                        updated_rec = _parsed_to_record(det_parsed, existing=rec, now_iso=now_iso, is_baseline=False)
                        _evaluate_and_score_record(updated_rec, config, today_ist)
                        state["internships"][str(rec["internship_id"])] = updated_rec
                        _, reopened, meaningful, reopen_reasons, _changed = _detect_changes(old_copy, updated_rec, today_ist)
                        if reopened:
                            reopened_count += 1
                            updated_rec["last_updated_at"] = now_iso
                            summary_txt = "; ".join(reopen_reasons)
                            updated_rec["changes"].append({"event_type": "reopened", "summary": summary_txt, "detected_at": now_iso})
                            if not dry_run and _should_notify(updated_rec, config):
                                text, buttons = format_internship_notification(
                                    updated_rec, event_type="reopened", tz=config.tzinfo, change_summary=summary_txt, detected_iso=now_iso
                                )
                                _enqueue_notification(
                                    state,
                                    dedupe_key=f"reopened:{updated_rec['internship_id']}:{str(updated_rec['content_hash'])[:12]}",
                                    internship_id=updated_rec["internship_id"],
                                    event_type="reopened",
                                    text=text,
                                    buttons=buttons,
                                    now_iso=now_iso,
                                )
                        elif meaningful:
                            updated_rec["last_updated_at"] = now_iso
                    except RateLimitedError:
                        break
                    except PortalScraperError as exc:
                        detail_errors += 1
                        logger.debug("Rotating detail refresh failed for %s: %s", rec.get("slug"), exc)

            # Mark vanished listings that have now expired
            for key, rec in state["internships"].items():
                if int(key) not in raw_items:
                    dl_raw = rec.get("deadline")
                    if dl_raw:
                        try:
                            if date.fromisoformat(str(dl_raw)[:10]) < today_ist:
                                rec["matches_filters"] = False
                                rec["application_status"] = "Expired"
                        except ValueError:
                            pass

            api_requests = api.stats.api_requests
            rate_limit_remaining = api.stats.rate_limit_remaining

        meta = _recompute_meta(state, today_ist)

        if is_baseline:
            state["baseline_completed"] = True
            if not dry_run:
                top_sorted = sorted(
                    [r for r in state["internships"].values() if r.get("matches_filters")],
                    key=lambda r: (not r.get("company_under_scrutiny"), int(r.get("profile_match_score") or 0)),
                    reverse=True,
                )
                text, buttons = format_baseline_summary(
                    total_saved=meta["total_discovered"],
                    active_free_remote=meta["active_free_remote_count"],
                    matching_total=meta["matching_count"],
                    open_matching=meta["open_matching_count"],
                    under_scrutiny_matching=meta["under_scrutiny_matching_count"],
                    top_matches=top_sorted[:5],
                    tz=config.tzinfo,
                    detected_iso=now_iso,
                )
                _enqueue_notification(
                    state,
                    dedupe_key="baseline_summary:initial",
                    internship_id=None,
                    event_type="baseline_summary",
                    text=text,
                    buttons=buttons,
                    now_iso=now_iso,
                )

        sent_count, failed_count = (0, 0) if dry_run else await _flush_pending_notifications(state, config, tg)
        meta = _recompute_meta(state, today_ist)
        duration_ms = int((time.monotonic() - started) * 1000)
        status = "partial" if detail_errors > 0 else "success"
        err_summary = f"{detail_errors} detail fetch(es) failed" if detail_errors > 0 else None
        state["last_successful_scan_at"] = now_iso

        if not dry_run:
            state["scan_history"].append(
                {
                    "started_at": now_iso,
                    "finished_at": utc_now_iso(),
                    "duration_ms": duration_ms,
                    "status": status,
                    "trigger": trigger,
                    "is_baseline": is_baseline,
                    "total_fetched": len(raw_items),
                    "new_found": new_count,
                    "updated_found": updated_count,
                    "reopened_found": reopened_count,
                    "transitioned_found": transitioned_count,
                    "matching_count": meta["matching_count"],
                    "notifications_sent": sent_count,
                    "notifications_failed": failed_count,
                    "api_requests": api_requests,
                    "rate_limit_remaining": rate_limit_remaining,
                    "error_summary": err_summary,
                }
            )

        return ScanResult(
            status=status,
            is_baseline=is_baseline,
            dry_run=dry_run,
            total_fetched=len(raw_items),
            new_found=new_count,
            updated_found=updated_count,
            reopened_found=reopened_count,
            transitioned_found=transitioned_count,
            matching_count=meta["matching_count"],
            open_matching_count=meta["open_matching_count"],
            under_scrutiny_matching_count=meta["under_scrutiny_matching_count"],
            notifications_sent=sent_count,
            notifications_failed=failed_count,
            notifications_pending=meta["notifications_pending_count"],
            api_requests=api_requests,
            rate_limit_remaining=rate_limit_remaining,
            duration_ms=duration_ms,
            error_message=err_summary,
        )

    except Exception as exc:
        duration_ms = int((time.monotonic() - started) * 1000)
        safe_err = redact_text(str(exc), config.secrets_to_redact())[:500]
        logger.error("Scan failed: %s", safe_err)
        if not dry_run:
            _record_error(state, config, "monitor", safe_err)
            state["scan_history"].append(
                {
                    "started_at": now_iso,
                    "finished_at": utc_now_iso(),
                    "duration_ms": duration_ms,
                    "status": "error",
                    "trigger": trigger,
                    "is_baseline": is_baseline,
                    "total_fetched": 0,
                    "new_found": 0,
                    "updated_found": 0,
                    "reopened_found": 0,
                    "transitioned_found": 0,
                    "matching_count": int((state.get("meta") or {}).get("matching_count") or 0),
                    "notifications_sent": 0,
                    "notifications_failed": 0,
                    "api_requests": getattr(getattr(client, "stats", None), "api_requests", 0),
                    "rate_limit_remaining": getattr(getattr(client, "stats", None), "rate_limit_remaining", None),
                    "error_summary": safe_err,
                }
            )
            await _maybe_send_error_alert(state, config, tg, safe_err)

        return ScanResult(
            status="error",
            is_baseline=is_baseline,
            dry_run=dry_run,
            duration_ms=duration_ms,
            error_message=safe_err,
        )


class _AsyncNoop:
    def __init__(self, obj: Any) -> None:
        self._obj = obj

    async def __aenter__(self) -> Any:
        return self._obj

    async def __aexit__(self, *_args: object) -> None:
        return None
