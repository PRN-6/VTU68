"""Deterministic weighted keyword matching and scoring (0-100, no paid LLM APIs)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from vtu68.parser import ParsedInternship


@dataclass(frozen=True, slots=True)
class WeightedTerm:
    label: str
    pattern: re.Pattern[str]
    weight: float


def _c(expr: str) -> re.Pattern[str]:
    return re.compile(expr, re.IGNORECASE)


PREFERRED_ROLES: tuple[WeightedTerm, ...] = (
    WeightedTerm("Full Stack Development", _c(r"\bfull\s*-?\s*stack\b"), 1.0),
    WeightedTerm("Software Development", _c(r"\bsoftware\s+dev(?:elopment|eloper)?\b"), 1.0),
    WeightedTerm("Software Engineering", _c(r"\bsoftware\s+engineer(?:ing)?\b"), 1.0),
    WeightedTerm("Frontend Development", _c(r"\bfront\s*-?\s*end\b"), 0.9),
    WeightedTerm("Backend Development", _c(r"\bback\s*-?\s*end\b"), 0.9),
    WeightedTerm("Python Development", _c(r"\bpython(?:\s+(?:dev(?:elopment|eloper)?|engineer|intern))?\b"), 0.95),
    WeightedTerm("Artificial Intelligence", _c(r"\b(?:artificial\s+intelligence|ai\s+engineer(?:ing)?|ai\s+intern|ai\s+assisted|ai\s*&\s*ml|ai\s*/\s*ml|python\s*&\s*ai)\b"), 0.95),
    WeightedTerm("Machine Learning", _c(r"\b(?:machine\s+learning|ml\s+engineer(?:ing)?|ai\s*/\s*ml|ai\s*&\s*ml)\b"), 0.95),
    WeightedTerm("Generative AI", _c(r"\b(?:generative\s+ai|gen\s*-?\s*ai|llm(?:s)?|large\s+language\s+model\w*|rag)\b"), 1.0),
    WeightedTerm("AI Agents", _c(r"\b(?:ai\s+agents?|agentic\s+ai|multi\s*-?\s*agent)\b"), 1.0),
    WeightedTerm("Computer Vision", _c(r"\b(?:computer\s+vision|opencv|image\s+processing|object\s+detection)\b"), 1.0),
    WeightedTerm("NLP", _c(r"\b(?:nlp|natural\s+language\s+processing|text\s+analytics)\b"), 0.9),
    WeightedTerm("DevOps", _c(r"\b(?:devops|devsecops|site\s+reliability|sre|ci\s*/\s*cd|cloud\s+infrastructure)\b"), 0.9),
    WeightedTerm("Automation", _c(r"\b(?:automation|workflow\s+automation|rpa|test\s+automation|qa\s+automation)\b"), 0.9),
    WeightedTerm("Web Development", _c(r"\b(?:web\s+dev(?:elopment|eloper)?|web\s+app(?:lication)?s?)\b"), 0.9),
    WeightedTerm("Web Experience Engineering", _c(r"\bweb\s+experience(?:\s+engineer(?:ing)?)?\b"), 1.0),
    WeightedTerm("UI/UX Development", _c(r"\b(?:ui\s*/\s*ux|ux\s*/\s*ui|ui\s+dev(?:eloper|elopment)?|ux\s+engineer(?:ing)?)\b"), 0.8),
    WeightedTerm("Software Testing & QA", _c(r"\b(?:software\s+test(?:ing|er)?|qa\b|quality\s+assurance|sdet|manual\s+testing|automation\s+testing)\b"), 0.85),
    WeightedTerm("Data Science", _c(r"\b(?:data\s+scien(?:ce|tist)|data\s+analytics|data\s+analyst|data\s+engineering)\b"), 0.8),
    WeightedTerm("Cybersecurity", _c(r"\b(?:cyber\s*security|infosec|ctf|penetration\s+test\w*|security\s+engineer|security\s+intern|application\s+security)\b"), 0.75),
    WeightedTerm("Three.js & 3D Web", _c(r"\b(?:three\.?js|webgl|3d\s+web|react\s+three\s+fiber|babylon\.?js)\b"), 1.0),
)

CANDIDATE_SKILLS: tuple[WeightedTerm, ...] = (
    WeightedTerm("Python", _c(r"\bpython\b"), 1.2),
    WeightedTerm("Java", _c(r"\bjava\b(?!\s*script)"), 0.9),
    WeightedTerm("JavaScript", _c(r"\b(?:javascript|js\b|ecmascript|es6)\b"), 1.1),
    WeightedTerm("TypeScript", _c(r"\b(?:typescript|ts\b)\b"), 1.1),
    WeightedTerm("React.js", _c(r"\b(?:react(?:\.?js)?|reactjs|next\.?js)\b"), 1.2),
    WeightedTerm("Node.js", _c(r"\bnode(?:\.?js)?\b"), 1.1),
    WeightedTerm("Express.js", _c(r"\bexpress(?:\.?js)?\b"), 0.9),
    WeightedTerm("FastAPI", _c(r"\bfast\s*api\b"), 1.2),
    WeightedTerm("MongoDB", _c(r"\b(?:mongodb|mongo\b|mongoose)\b"), 1.0),
    WeightedTerm("HTML", _c(r"\bhtml5?\b"), 0.7),
    WeightedTerm("CSS", _c(r"\bcss3?\b"), 0.7),
    WeightedTerm("Tailwind CSS", _c(r"\btailwind(?:\s*css)?\b"), 1.0),
    WeightedTerm("REST APIs", _c(r"\b(?:rest(?:ful)?\s*api(?:s)?|api\s+integration|api\s+development|web\s+api(?:s)?)\b"), 1.0),
    WeightedTerm("Git", _c(r"\b(?:git|github|gitlab|version\s+control)\b"), 0.8),
    WeightedTerm("GitHub Actions", _c(r"\b(?:github\s+actions|ci\s*/\s*cd|continuous\s+integration)\b"), 1.0),
    WeightedTerm("AI Integration", _c(r"\b(?:ai\s+integration|openai|gemini|llm(?:s)?|langchain|rag|prompt\s+engineering|generative\s+ai|gen\s*-?\s*ai|ai\s+agents?|artificial\s+intelligence)\b"), 1.2),
    WeightedTerm("Automation", _c(r"\b(?:automation|automate|selenium|playwright|n8n|zapier|workflow\s+automation|scripting)\b"), 1.0),
    WeightedTerm("Computer Vision", _c(r"\b(?:computer\s+vision|opencv|yolo|image\s+recognition|vision\s+ai)\b"), 1.1),
    WeightedTerm("Three.js", _c(r"\b(?:three\.?js|webgl|3d\s+web|react\s+three\s+fiber)\b"), 1.1),
    WeightedTerm("Software Testing", _c(r"\b(?:software\s+test(?:ing|er)?|pytest|jest|unit\s+test(?:ing)?|qa\b|quality\s+assurance|e2e\s+test(?:ing)?|end-to-end\s+test(?:ing)?|playwright|cypress|selenium)\b"), 1.0),
)

BONUS_STACK_RE = _c(
    r"\b(?:docker|kubernetes|postgresql|postgres|redis|graphql|vite|shadcn|prisma|sqlalchemy|aws|azure|gcp|linux|nginx|flask|django|pytorch|tensorflow|huggingface|fastapi|langchain|playwright|pytest)\b"
)
IT_CATEGORIES_RE = _c(
    r"\b(?:software|it|information\s+technology|web|ai|artificial\s+intelligence|machine\s+learning|data|cyber|cloud|devops|qa|testing|automation|ui/ux)\b"
)


@dataclass(slots=True)
class MatchResult:
    score: int
    matched_skills: list[str] = field(default_factory=list)
    matched_roles: list[str] = field(default_factory=list)
    breakdown: dict[str, Any] = field(default_factory=dict)


def score_internship(
    item: ParsedInternship,
    *,
    mca_eligibility: str = "Unspecified",
    is_relevant_it: bool = True,
    extra_preferred_keywords: list[str] | None = None,
) -> MatchResult:
    title = item.role
    skills_text = " | ".join(item.required_skills)
    tags_text = " | ".join(item.tags + item.categories)
    body_text = f"{item.description}\n{item.content_text}"

    matched_roles: list[str] = []
    role_points = 0.0
    for term in PREFERRED_ROLES:
        if term.pattern.search(title):
            matched_roles.append(term.label)
            role_points += 24.0 * term.weight
        elif term.pattern.search(tags_text):
            matched_roles.append(term.label)
            role_points += 14.0 * term.weight
        elif term.pattern.search(body_text):
            matched_roles.append(term.label)
            role_points += 6.0 * term.weight

    extra_points = 0.0
    if extra_preferred_keywords:
        haystack = f"{title} {skills_text} {tags_text} {body_text}".lower()
        for kw in extra_preferred_keywords:
            clean = kw.strip().lower()
            if clean and clean in haystack:
                extra_points += 5.0
                if kw.strip() not in matched_roles:
                    matched_roles.append(kw.strip())

    role_score = min(35.0, role_points + extra_points)

    matched_skills: list[str] = []
    skill_points = 0.0
    for skill in CANDIDATE_SKILLS:
        if skill.pattern.search(skills_text) or skill.pattern.search(title):
            matched_skills.append(skill.label)
            skill_points += 11.0 * skill.weight
        elif skill.pattern.search(tags_text):
            matched_skills.append(skill.label)
            skill_points += 7.5 * skill.weight
        elif skill.pattern.search(body_text):
            matched_skills.append(skill.label)
            skill_points += 4.5 * skill.weight

    skill_score = min(45.0, skill_points)

    category_bonus = 6.0 if (IT_CATEGORIES_RE.search(tags_text) or is_relevant_it) else 0.0
    bonus_hits = {m.group(0).lower() for m in BONUS_STACK_RE.finditer(f"{title} {skills_text} {body_text}")}
    stack_bonus = min(6.0, len(bonus_hits) * 2.0)
    mca_bonus = 4.0 if mca_eligibility == "Eligible" else 0.0
    offer_bonus = 4.0 if (item.is_job_offer or (item.stipend and item.stipend.strip())) else 0.0

    if not item.required_skills and role_score >= 22.0 and not matched_skills:
        role_score = min(35.0, role_score + 6.0)

    bonus_total = min(20.0, category_bonus + stack_bonus + mca_bonus + offer_bonus)
    raw_total = min(25.0, (role_score * 0.25) + (skill_score * 0.25)) if not is_relevant_it else (role_score + skill_score + bonus_total)
    final_score = int(max(0, min(100, round(raw_total))))

    return MatchResult(
        score=final_score,
        matched_skills=matched_skills,
        matched_roles=matched_roles,
        breakdown={
            "role_score": round(role_score, 1),
            "role_max": 35,
            "skill_score": round(skill_score, 1),
            "skill_max": 45,
            "category_bonus": round(category_bonus, 1),
            "stack_bonus": round(stack_bonus, 1),
            "mca_bonus": round(mca_bonus, 1),
            "offer_bonus": round(offer_bonus, 1),
            "bonus_total": round(bonus_total, 1),
            "bonus_max": 20,
            "bonus_keywords": sorted(bonus_hits),
        },
    )
