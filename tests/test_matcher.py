from __future__ import annotations

from datetime import date

from vtu68.filters import evaluate_filters
from vtu68.matcher import score_internship
from vtu68.parser import parse_api_internship


def test_scores_real_listings_and_respects_boundaries(detail_fullstack_json, detail_marketing_json, sample_today: date) -> None:
    p_fs = parse_api_internship(detail_fullstack_json, portal_origin="https://vtu.internyet.in", today=sample_today, is_detail=True)
    f_fs = evaluate_filters(p_fs, today=sample_today)
    m_fs = score_internship(p_fs, mca_eligibility=f_fs.mca_eligibility, is_relevant_it=f_fs.is_relevant_it)
    assert m_fs.score >= 70
    assert "React.js" in m_fs.matched_skills

    p_mk = parse_api_internship(detail_marketing_json, portal_origin="https://vtu.internyet.in", today=sample_today, is_detail=True)
    f_mk = evaluate_filters(p_mk, today=sample_today)
    m_mk = score_internship(p_mk, mca_eligibility=f_mk.mca_eligibility, is_relevant_it=f_mk.is_relevant_it)
    assert m_mk.score <= 25

    boundary = {
        "id": 999,
        "slug": "999-test",
        "title": "Operations Coordinator",
        "type": "Free",
        "work_mode": "Remote",
        "deadline": "2026-12-31",
        "description": "Email domain maintenance, digital success, JavaScript only, XML.",
        "company": {"name": "Test", "slug": "test", "is_application_enabled": True, "is_under_scrutiny": False, "status": {"value": 2, "label": "Published"}},
    }
    p_b = parse_api_internship(boundary, portal_origin="https://vtu.internyet.in", today=sample_today, is_detail=True)
    m_b = score_internship(p_b, mca_eligibility="Unspecified", is_relevant_it=True)
    assert "Java" not in m_b.matched_skills
    assert "JavaScript" in m_b.matched_skills
    assert "Git" not in m_b.matched_skills
    assert "CSS" not in m_b.matched_skills
    assert "AI Integration" not in m_b.matched_skills
    assert "Machine Learning" not in m_b.matched_roles
