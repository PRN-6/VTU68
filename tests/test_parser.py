from __future__ import annotations

from datetime import date

from vtu68.parser import format_amount_string, normalize_duration, parse_api_internship, parse_deadline, strip_html
from vtu68.security import validate_http_url


def test_parse_real_fullstack_detail(detail_fullstack_json, sample_today: date) -> None:
    parsed = parse_api_internship(detail_fullstack_json, portal_origin="https://vtu.internyet.in", today=sample_today, is_detail=True)
    assert parsed.internship_id == 21781
    assert parsed.internship_type == "Free"
    assert parsed.internship_mode == "Remote"
    assert parsed.duration_display == "3 months"
    assert parsed.deadline == date(2026, 12, 31)
    assert parsed.application_status == "Unverified"
    assert parsed.apply_url_verified is True


def test_resubmitted_company_status_value_4_is_not_closed(detail_fullstack_json, sample_today: date) -> None:
    payload = dict(detail_fullstack_json)
    payload["company"] = dict(
        detail_fullstack_json["company"],
        is_under_scrutiny=True,
        status={"value": 4, "label": "Re-submitted"},
    )
    parsed = parse_api_internship(payload, portal_origin="https://vtu.internyet.in", today=sample_today, is_detail=True)
    assert parsed.application_status == "Restricted (Under Scrutiny)"
    assert parsed.application_url is None


def test_formatting_and_url_safety() -> None:
    assert normalize_duration("4") == "4 months"
    assert normalize_duration("1") == "1 month"
    assert normalize_duration("3 month") == "3 months"
    assert format_amount_string("240000") == "₹2,40,000"
    assert parse_deadline("2026-12-31") == date(2026, 12, 31)
    assert validate_http_url("https://example.com") == "https://example.com"
    assert validate_http_url("javascript:alert(1)") is None
    assert strip_html("plain filename-like.txt") == "plain filename-like.txt"
    assert strip_html("<p>Hello <b>world</b></p>") == "Hello world"
