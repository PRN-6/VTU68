"""Parse and normalize raw JSON payloads from the official VTU Internyet v2 API."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any
from urllib.parse import quote

from bs4 import BeautifulSoup

from vtu68.security import validate_http_url

MONTH_NUM_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(?:months?|mos?|m)?\s*$", re.IGNORECASE)
WHITESPACE_RE = re.compile(r"[ \t]+")
MULTI_NEWLINE_RE = re.compile(r"\n{3,}")
NUMBER_RE = re.compile(r"[^\d.]")


def strip_html(raw: str | None) -> str:
    """Convert HTML content to clean plain text without invoking BeautifulSoup on non-HTML strings."""
    if not raw:
        return ""
    if "<" not in raw or ">" not in raw:
        text = raw
    else:
        soup = BeautifulSoup(raw, "html.parser")
        for tag in soup.find_all(["br", "p", "div", "li", "tr", "h1", "h2", "h3", "h4"]):
            tag.append("\n")
        text = soup.get_text(" ", strip=False)
    lines = [WHITESPACE_RE.sub(" ", line).strip() for line in text.splitlines()]
    joined = "\n".join(line for line in lines if line)
    return MULTI_NEWLINE_RE.sub("\n\n", joined).strip()


def parse_deadline(raw: str | None) -> date | None:
    if not raw or not isinstance(raw, str):
        return None
    value = raw.strip()
    if not value:
        return None
    if len(value) >= 10 and re.match(r"^\d{4}-\d{2}-\d{2}", value):
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            pass
    for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%d %b %Y", "%d %B %Y"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    return None


def parse_numeric_amount(raw: Any) -> float | None:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    text = str(raw).strip()
    if not text:
        return None
    part = text.split("-", 1)[0].strip() if "-" in text else text
    cleaned = NUMBER_RE.sub("", part)
    if not cleaned:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def format_inr(value: float) -> str:
    whole = int(round(value))
    s = str(abs(whole))
    if len(s) > 3:
        last3 = s[-3:]
        rest = s[:-3]
        groups: list[str] = []
        while len(rest) > 2:
            groups.insert(0, rest[-2:])
            rest = rest[:-2]
        if rest:
            groups.insert(0, rest)
        formatted = ",".join(groups) + "," + last3
    else:
        formatted = s
    return f"{'-' if whole < 0 else ''}₹{formatted}"


def format_amount_string(raw: Any) -> str | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    if "-" in text:
        parts = [parse_numeric_amount(p) for p in text.split("-", 1)]
        if all(p is not None for p in parts):
            return f"{format_inr(parts[0])} - {format_inr(parts[1])}"  # type: ignore[arg-type]
    num = parse_numeric_amount(text)
    return format_inr(num) if num is not None else text


def normalize_duration(raw: Any) -> str:
    if raw is None:
        return "Not specified"
    text = str(raw).strip()
    if not text:
        return "Not specified"
    m = MONTH_NUM_RE.match(text)
    if m:
        num = float(m.group(1))
        label = str(int(num)) if num.is_integer() else m.group(1)
        return f"{label} month" if num == 1 else f"{label} months"
    return text


def _normalize_string_list(raw: Any) -> list[str]:
    if not isinstance(raw, list):
        return []
    seen: set[str] = set()
    out: list[str] = []
    for item in raw:
        name = str(item.get("name") or item.get("label") or item.get("title") or "").strip() if isinstance(item, dict) else str(item).strip()
        if name and name.lower() not in seen:
            seen.add(name.lower())
            out.append(name)
    return out


def compute_application_status(
    *,
    is_closed_or_removed: bool,
    company_status_label: str | None,
    company_under_scrutiny: bool,
    is_application_enabled: bool | None,
    company_application_enabled: bool | None,
    deadline: date | None,
    today: date,
) -> str:
    """Compute honest application status from public VTU API flags.

    Note: company.status.value == 4 means 'Re-submitted' on the company object
    (NOT 'Closed'). Only explicit closed/removed/suspended labels or
    is_closed_or_removed denote Closed. Applicant counts and caps are not exposed
    by the public API, so open listings are honestly labeled 'Unverified'.
    """
    status_low = (company_status_label or "").strip().lower()
    if is_closed_or_removed or status_low in {"closed", "removed", "suspended"}:
        return "Closed"
    if deadline is not None and deadline < today:
        return "Expired"
    if company_under_scrutiny:
        return "Restricted (Under Scrutiny)"
    if is_application_enabled is False or company_application_enabled is False:
        return "Applications Disabled"
    return "Unverified"


@dataclass(slots=True)
class ParsedInternship:
    internship_id: int
    slug: str
    company_name: str
    company_slug: str | None
    role: str
    description: str
    content_text: str
    required_skills: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    categories: list[str] = field(default_factory=list)
    internship_type: str = ""
    fee: str | None = None
    internship_mode: str = ""
    duration_raw: str | None = None
    duration_display: str = "Not specified"
    stipend: str | None = None
    is_job_offer: bool = False
    job_offer_package: str | None = None
    total_positions: int | None = None
    deadline: date | None = None
    deadline_raw: str | None = None
    application_url: str | None = None
    details_url: str = ""
    company_website: str | None = None
    company_profile_url: str | None = None
    apply_url_verified: bool = False
    is_closed_or_removed: bool = False
    is_application_enabled: bool | None = None
    company_application_enabled: bool | None = None
    company_under_scrutiny: bool = False
    company_status_value: int | None = None
    company_status_label: str | None = None
    application_status: str = "Unverified"
    has_detail: bool = False
    content_hash: str = ""

    @property
    def combined_text(self) -> str:
        return "\n".join(
            p
            for p in [
                self.role,
                self.description,
                self.content_text,
                " ".join(self.required_skills),
                " ".join(self.tags),
                " ".join(self.categories),
            ]
            if p
        )


def compute_content_hash(item: ParsedInternship) -> str:
    canonical = {
        "title": item.role.strip(),
        "company": item.company_name.strip(),
        "type": item.internship_type.strip(),
        "fee": (item.fee or "").strip(),
        "mode": item.internship_mode.strip(),
        "duration": item.duration_display.strip(),
        "stipend": (item.stipend or "").strip(),
        "is_job_offer": item.is_job_offer,
        "job_offer_package": (item.job_offer_package or "").strip(),
        "deadline": item.deadline.isoformat() if item.deadline else "",
        "total_positions": item.total_positions,
        "skills": sorted(s.lower() for s in item.required_skills),
        "description": item.description.strip(),
        "content_excerpt": item.content_text[:2000].strip(),
        "is_closed_or_removed": item.is_closed_or_removed,
        "is_application_enabled": item.is_application_enabled,
        "company_application_enabled": item.company_application_enabled,
        "company_under_scrutiny": item.company_under_scrutiny,
        "company_status_label": (item.company_status_label or "").strip(),
    }
    return hashlib.sha256(json.dumps(canonical, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def parse_api_internship(
    payload: dict[str, Any],
    *,
    portal_origin: str,
    today: date,
    is_detail: bool = False,
) -> ParsedInternship:
    if not isinstance(payload, dict):
        raise ValueError("Internship payload must be a JSON object")
    raw_id = payload.get("id")
    if raw_id is None:
        raise ValueError("Internship payload missing 'id'")
    internship_id = int(raw_id)

    slug = str(payload.get("slug") or "").strip()
    if not slug:
        raise ValueError(f"Internship {internship_id} missing 'slug'")

    company = payload.get("company") if isinstance(payload.get("company"), dict) else {}
    status_obj = company.get("status") if isinstance(company.get("status"), dict) else {}

    company_name = str(company.get("name") or "Unknown Company").strip()
    company_slug = str(company.get("slug") or "").strip() or None
    company_website = validate_http_url(company.get("website_url"))

    origin = portal_origin.rstrip("/")
    encoded_slug = quote(slug, safe="-_.")
    details_url = validate_http_url(f"{origin}/internships/{encoded_slug}") or f"{origin}/internships/{encoded_slug}"
    company_profile_url = (
        validate_http_url(f"{origin}/companies/{quote(company_slug, safe='-_.')}") if company_slug else None
    )

    deadline_raw = str(payload.get("deadline") or "").strip() or None
    deadline = parse_deadline(deadline_raw)

    is_closed = bool(payload.get("is_closed_or_removed", False))
    is_app_enabled = bool(payload["is_application_enabled"]) if payload.get("is_application_enabled") is not None else None
    comp_app_enabled = bool(company["is_application_enabled"]) if company.get("is_application_enabled") is not None else None
    comp_scrutiny = bool(company.get("is_under_scrutiny", False))
    comp_status_val = int(status_obj["value"]) if status_obj.get("value") is not None else None
    comp_status_label = str(status_obj.get("label") or "").strip() or None

    app_status = compute_application_status(
        is_closed_or_removed=is_closed,
        company_status_label=comp_status_label,
        company_under_scrutiny=comp_scrutiny,
        is_application_enabled=is_app_enabled,
        company_application_enabled=comp_app_enabled,
        deadline=deadline,
        today=today,
    )

    can_apply = app_status not in {"Closed", "Expired", "Restricted (Under Scrutiny)", "Applications Disabled"}
    application_url = (
        validate_http_url(f"{origin}/dashboard/student/apply-to-internship/{encoded_slug}") if can_apply else None
    )

    raw_pos = payload.get("total_positions")
    total_positions: int | None = None
    if raw_pos is not None and not isinstance(raw_pos, bool):
        try:
            total_positions = int(raw_pos)
        except (TypeError, ValueError):
            total_positions = None

    raw_fee = payload.get("fee")
    fee_str = str(raw_fee).strip() if raw_fee is not None and str(raw_fee).strip() != "" else None
    raw_stipend = payload.get("stipend")
    stipend_str = str(raw_stipend).strip() if raw_stipend is not None and str(raw_stipend).strip() != "" else None
    raw_pkg = payload.get("job_offer_package")
    pkg_str = str(raw_pkg).strip() if raw_pkg is not None and str(raw_pkg).strip() != "" else None
    duration_raw = str(payload.get("duration") or "").strip() or None

    parsed = ParsedInternship(
        internship_id=internship_id,
        slug=slug,
        company_name=company_name,
        company_slug=company_slug,
        role=str(payload.get("title") or payload.get("name") or "Untitled Internship").strip(),
        description=strip_html(payload.get("description")),
        content_text=strip_html(payload.get("content")) if is_detail else "",
        required_skills=_normalize_string_list(payload.get("skills")),
        tags=_normalize_string_list(payload.get("tags")),
        categories=_normalize_string_list(payload.get("categories")),
        internship_type=str(payload.get("type") or "").strip(),
        fee=fee_str,
        internship_mode=str(payload.get("work_mode") or "").strip(),
        duration_raw=duration_raw,
        duration_display=normalize_duration(duration_raw),
        stipend=stipend_str,
        is_job_offer=bool(payload.get("is_job_offer", False)),
        job_offer_package=pkg_str,
        total_positions=total_positions,
        deadline=deadline,
        deadline_raw=deadline_raw,
        application_url=application_url,
        details_url=details_url,
        company_website=company_website,
        company_profile_url=company_profile_url,
        apply_url_verified=bool(application_url),
        is_closed_or_removed=is_closed,
        is_application_enabled=is_app_enabled,
        company_application_enabled=comp_app_enabled,
        company_under_scrutiny=comp_scrutiny,
        company_status_value=comp_status_val,
        company_status_label=comp_status_label,
        application_status=app_status,
        has_detail=is_detail,
    )
    parsed.content_hash = compute_content_hash(parsed)
    return parsed
