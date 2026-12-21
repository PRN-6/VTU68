from __future__ import annotations

from datetime import date

from vtu68.filters import evaluate_filters
from vtu68.parser import parse_api_internship


def test_accepts_fullstack_and_rejects_marketing_paid_onsite_expired(
    detail_fullstack_json, detail_marketing_json, detail_paid_json, sample_today: date
) -> None:
    p_fs = parse_api_internship(detail_fullstack_json, portal_origin="https://vtu.internyet.in", today=sample_today, is_detail=True)
    assert evaluate_filters(p_fs, today=sample_today).matches is True

    p_mk = parse_api_internship(detail_marketing_json, portal_origin="https://vtu.internyet.in", today=sample_today, is_detail=True)
    assert evaluate_filters(p_mk, today=sample_today).matches is False

    p_pd = parse_api_internship(detail_paid_json, portal_origin="https://vtu.internyet.in", today=sample_today, is_detail=True)
    assert evaluate_filters(p_pd, today=sample_today).matches is False

    onsite = dict(detail_fullstack_json, work_mode="Onsite")
    assert evaluate_filters(parse_api_internship(onsite, portal_origin="https://vtu.internyet.in", today=sample_today, is_detail=True), today=sample_today).matches is False

    expired = dict(detail_fullstack_json, deadline="2026-12-20")
    assert evaluate_filters(parse_api_internship(expired, portal_origin="https://vtu.internyet.in", today=sample_today, is_detail=True), today=sample_today).matches is False


def test_mca_eligibility(detail_fullstack_json, sample_today: date) -> None:
    excl = dict(detail_fullstack_json, content="<p>MCA students are not eligible.</p>")
    res = evaluate_filters(parse_api_internship(excl, portal_origin="https://vtu.internyet.in", today=sample_today, is_detail=True), today=sample_today)
    assert res.mca_eligibility == "Restricted"
    assert res.matches is False

    ok = dict(detail_fullstack_json, content="<p>B.E./B.Tech/MCA eligible.</p>")
    res_ok = evaluate_filters(parse_api_internship(ok, portal_origin="https://vtu.internyet.in", today=sample_today, is_detail=True), today=sample_today)
    assert res_ok.mca_eligibility == "Eligible"
    assert res_ok.matches is True
