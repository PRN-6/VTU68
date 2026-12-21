"""Atomic persistent JSON state management and sanitized GitHub Pages dashboard export."""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
MAX_SCAN_HISTORY = 100
MAX_ERROR_HISTORY = 50
MAX_CHANGES_PER_ITEM = 10
MAX_SENT_KEYS = 5000


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_iso_utc(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def empty_state() -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "baseline_completed": False,
        "last_successful_scan_at": None,
        "last_error_at": None,
        "last_error_alert_at": None,
        "internships": {},
        "sent_notifications": {},
        "pending_notifications": [],
        "scan_history": [],
        "error_history": [],
        "meta": {
            "total_discovered": 0,
            "active_free_remote_count": 0,
            "matching_count": 0,
            "open_matching_count": 0,
            "under_scrutiny_matching_count": 0,
            "new_count": 0,
            "expired_count": 0,
            "notifications_sent_total": 0,
            "notifications_pending_count": 0,
            "notifications_failed_count": 0,
        },
    }


def load_state(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return empty_state()
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"State file {path} is corrupted (expected JSON object)")
    base = empty_state()
    base.update(raw)
    base.setdefault("internships", {})
    base.setdefault("sent_notifications", {})
    base.setdefault("pending_notifications", [])
    base.setdefault("scan_history", [])
    base.setdefault("error_history", [])
    base.setdefault("meta", empty_state()["meta"])
    return base


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(data, indent=2, sort_keys=False, ensure_ascii=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(serialized)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def prune_state(state: dict[str, Any]) -> None:
    if len(state["scan_history"]) > MAX_SCAN_HISTORY:
        state["scan_history"] = state["scan_history"][-MAX_SCAN_HISTORY:]
    if len(state["error_history"]) > MAX_ERROR_HISTORY:
        state["error_history"] = state["error_history"][-MAX_ERROR_HISTORY:]
    for rec in state["internships"].values():
        changes = rec.get("changes")
        if isinstance(changes, list) and len(changes) > MAX_CHANGES_PER_ITEM:
            rec["changes"] = changes[-MAX_CHANGES_PER_ITEM:]
    # Keep newest sent notification keys if dictionary ever grows huge
    sent = state["sent_notifications"]
    if len(sent) > MAX_SENT_KEYS:
        ordered = sorted(sent.items(), key=lambda kv: str(kv[1].get("sent_at") or ""))
        state["sent_notifications"] = dict(ordered[-MAX_SENT_KEYS:])


def save_state(path: Path, state: dict[str, Any]) -> None:
    prune_state(state)
    _atomic_write_json(path, state)


def build_public_dashboard_payload(state: dict[str, Any], *, portal_url: str, timezone_name: str) -> dict[str, Any]:
    """Export strictly public, secret-free JSON feed for GitHub Pages static dashboard."""
    items: list[dict[str, Any]] = []
    for rec in state["internships"].values():
        items.append(
            {
                "id": rec["internship_id"],
                "company_name": rec["company_name"],
                "role": rec["role"],
                "internship_type": rec["internship_type"],
                "internship_mode": rec["internship_mode"],
                "duration_display": rec["duration_display"],
                "stipend": rec.get("stipend"),
                "is_job_offer": bool(rec.get("is_job_offer")),
                "job_offer_package": rec.get("job_offer_package"),
                "deadline": rec.get("deadline"),
                "required_skills": list(rec.get("required_skills") or [])[:12],
                "matched_skills": list(rec.get("matched_skills") or [])[:12],
                "matched_roles": list(rec.get("matched_roles") or [])[:8],
                "score_breakdown": rec.get("score_breakdown") or {},
                "profile_match_score": int(rec.get("profile_match_score") or 0),
                "application_status": rec.get("application_status") or "Unverified",
                "company_under_scrutiny": bool(rec.get("company_under_scrutiny")),
                "is_closed_or_removed": bool(rec.get("is_closed_or_removed")),
                "mca_eligibility": rec.get("mca_eligibility") or "Unspecified",
                "is_relevant_it": bool(rec.get("is_relevant_it")),
                "matches_filters": bool(rec.get("matches_filters")),
                "filter_reasons": list(rec.get("filter_reasons") or []),
                "is_new": bool(rec.get("is_new")),
                "description": (rec.get("description") or "")[:600],
                "application_url": rec.get("application_url"),
                "details_url": rec.get("details_url"),
                "company_website": rec.get("company_website"),
                "first_discovered_at": rec.get("first_discovered_at"),
                "last_updated_at": rec.get("last_updated_at"),
                "notification_status": rec.get("notification_status") or "baseline",
                "changes": list(rec.get("changes") or [])[-5:],
            }
        )

    items.sort(
        key=lambda x: (
            0 if x["matches_filters"] else 1,
            0 if not x["company_under_scrutiny"] else 1,
            -x["profile_match_score"],
            x["id"] * -1,
        )
    )

    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": utc_now_iso(),
        "portal_url": portal_url,
        "timezone": timezone_name,
        "baseline_completed": bool(state.get("baseline_completed")),
        "last_successful_scan_at": state.get("last_successful_scan_at"),
        "last_error_at": state.get("last_error_at"),
        "meta": state.get("meta") or {},
        "recent_scans": list(reversed(state.get("scan_history", [])[-25:])),
        "recent_errors": list(reversed(state.get("error_history", [])[-15:])),
        "internships": items,
    }


def save_dashboard_json(path: Path, state: dict[str, Any], *, portal_url: str, timezone_name: str) -> None:
    payload = build_public_dashboard_payload(state, portal_url=portal_url, timezone_name=timezone_name)
    _atomic_write_json(path, payload)
