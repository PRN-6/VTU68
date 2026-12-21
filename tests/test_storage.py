from __future__ import annotations

import json
from pathlib import Path

from vtu68.storage import empty_state, load_state, save_dashboard_json, save_state


def test_atomic_json_persistence_and_public_dashboard_sanitization(tmp_path: Path) -> None:
    state_file = tmp_path / "state.json"
    dash_file = tmp_path / "dashboard.json"

    state = empty_state()
    state["baseline_completed"] = True
    state["internships"]["42"] = {
        "internship_id": 42,
        "slug": "42-python-dev",
        "company_name": "Acme",
        "role": "Python Intern",
        "internship_type": "Free",
        "internship_mode": "Remote",
        "duration_display": "3 months",
        "deadline": "2099-12-31",
        "required_skills": ["Python"],
        "matched_skills": ["Python"],
        "matched_roles": ["Python Development"],
        "profile_match_score": 82,
        "application_status": "Unverified",
        "matches_filters": True,
        "is_relevant_it": True,
        "company_under_scrutiny": False,
        "is_new": True,
        "details_url": "https://vtu.internyet.in/internships/42-python-dev",
    }
    state["sent_notifications"]["new:42"] = {"event_type": "new", "internship_id": 42, "sent_at": "2026-12-21T14:00:00Z"}
    save_state(state_file, state)

    reloaded = load_state(state_file)
    assert reloaded["baseline_completed"] is True
    assert "new:42" in reloaded["sent_notifications"]
    assert reloaded["internships"]["42"]["role"] == "Python Intern"

    save_dashboard_json(dash_file, reloaded, portal_url="https://vtu.internyet.in/internships", timezone_name="Asia/Kolkata")
    dash_raw = dash_file.read_text(encoding="utf-8")
    dash = json.loads(dash_raw)
    assert "sent_notifications" not in dash
    assert "pending_notifications" not in dash
    assert dash["internships"][0]["id"] == 42
