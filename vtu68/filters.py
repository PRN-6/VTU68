"""Mandatory Free/Remote, deadline, MCA eligibility, and IT/software relevance filters."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from vtu68.parser import ParsedInternship, parse_numeric_amount

MCA_POSITIVE_RE = re.compile(
    r"\b(?:mca|m\.c\.a\.?|master\s+of\s+computer\s+applications|pg\s+students?|post\s*-?\s*graduates?|"
    r"any\s+(?:branch|degree|stream|discipline|graduate)|all\s+(?:branches|degrees|streams|disciplines|graduates)|"
    r"b\.?e\.?\s*/\s*b\.?tech\.?\s*/\s*mca|b\.?tech\.?\s*/\s*mca|cs\s*/\s*it\s*/\s*mca)\b",
    re.IGNORECASE,
)

MCA_EXPLICIT_EXCL_RE = re.compile(
    r"\b(?:not\s+(?:eligible|open)\s+for\s+mca|mca\s+(?:students?\s+)?(?:are\s+)?not\s+eligible|excluding\s+mca)\b",
    re.IGNORECASE,
)

MCA_NEGATIVE_RE = re.compile(
    r"(?:"
    r"\b(?:only\s+(?:for\s+)?|exclusively\s+(?:for\s+)?)(?:b\.?e\.?|b\.?tech\.?|ug|under\s*-?\s*graduates?)(?:\s*/\s*(?:b\.?e\.?|b\.?tech\.?))?\b|"
    r"\b(?:b\.?e\.?|b\.?tech\.?|under\s*-?\s*graduates?)(?:\s*/\s*(?:b\.?e\.?|b\.?tech\.?))?\s+only\b|"
    r"\b(?:7th|8th)\s*sem(?:ester)?\s+(?:b\.?e\.?|b\.?tech\.?)\s+only\b"
    r")",
    re.IGNORECASE,
)

NON_IT_TITLE_RE = re.compile(
    r"\b(?:"
    r"digital\s+marketing|seo|sem|social\s+media|content\s+writ\w*|copywrit\w*|"
    r"sales|business\s+development|bde|bda|lead\s+generation|telecall\w*|marketing|"
    r"hr|human\s+resource\w*|recruit\w*|talent\s+acquisition|"
    r"account(?:s|ing|ant)|finance|financial|audit|tax|bookkeep\w*|legal|law|"
    r"supply\s+chain|logistics|procurement|operations\s+intern|"
    r"civil\s+engineer\w*|structural|mechanical|automotive|hvac|thermal|manufacturing|"
    r"enclosures?|aesthetics|industrial\s+design|interior\s+design|architecture|"
    r"solidworks|autocad|catia|cad\s+design|pcb\s+design|vlsi|verilog|vhdl|fpga|asic|"
    r"chemical|biotech\w*|pharma\w*|food\s+tech|textile|agriculture|"
    r"video\s+edit\w*|photography|event\s+management|public\s+relations|campus\s+ambassador"
    r")\b",
    re.IGNORECASE,
)

STRONG_SOFTWARE_TITLE_RE = re.compile(
    r"\b(?:"
    r"software|full\s*-?\s*stack|front\s*-?\s*end|back\s*-?\s*end|web\s+dev\w*|"
    r"web\s+experience|python|java\b|javascript|typescript|react|node\.?js|fastapi|"
    r"devops|sre|cloud\s+engineer|qa\b|test(?:ing|er)|sdet|automation\s+engineer|"
    r"ai\b|artificial\s+intelligence|machine\s+learning|ml\b|gen\s*ai|generative\s+ai|"
    r"llm|ai\s+agents?|computer\s+vision|nlp|data\s+scien\w*|data\s+engineer|"
    r"cyber\s*security|infosec|ctf|pentest\w*|security\s+intern|security\s+engineer|"
    r"three\.?js|webgl|3d\s+web|ui\s*/\s*ux|ux\s*/\s*ui|ui\s+dev\w*|ux\s+dev\w*|"
    r"app\s+dev\w*|android|ios|flutter|mobile\s+dev\w*|database|sql|mongodb|"
    r"blockchain|developer|programmer|coding|backend|frontend|engineer\s+intern"
    r")\b",
    re.IGNORECASE,
)

HARDWARE_ONLY_TITLE_RE = re.compile(r"\b(?:robotics|embedded|electronics|electrical|hardware|iot)\b", re.IGNORECASE)
SOFTWARE_COMPANION_RE = re.compile(
    r"\b(?:python|c\+\+|ros|opencv|computer\s+vision|ai|machine\s+learning|firmware|"
    r"embedded\s+software|linux|api|web|react|node|django|fastapi|automation\s+script)\b",
    re.IGNORECASE,
)

IT_RELEVANCE_TERMS_RE = re.compile(
    r"\b(?:"
    r"software|developer|development|engineering|programming|coding|full\s*-?\s*stack|"
    r"front\s*-?\s*end|back\s*-?\s*end|web\s+app\w*|web\s+dev\w*|web\s+experience|"
    r"python|java|javascript|typescript|react(?:\.js)?|next\.?js|node(?:\.js)?|express(?:\.js)?|"
    r"fastapi|django|flask|rest\s*api\w*|graphql|mongodb|postgresql|mysql|sql|redis|"
    r"html5?|css3?|tailwind(?:\s*css)?|git|github|ci/cd|docker|kubernetes|devops|aws|gcp|azure|"
    r"artificial\s+intelligence|machine\s+learning|deep\s+learning|generative\s+ai|gen\s*ai|"
    r"ai\s+agents?|llm|rag|langchain|computer\s+vision|opencv|nlp|natural\s+language|"
    r"data\s+science|data\s+analyst|data\s+analytics|pandas|numpy|pytorch|tensorflow|scikit|"
    r"cyber\s*security|ctf|penetration\s+test\w*|ethical\s+hack\w*|owasp|soc\s+analyst|siem|"
    r"three\.?js|webgl|3d\s+web|shader|glsl|blender\s+web|"
    r"ui\s*/\s*ux|figma|wireframe|prototyping|design\s+system|"
    r"qa\b|quality\s+assurance|software\s+test\w*|automation\s+test\w*|selenium|playwright|cypress|pytest|jest|"
    r"automation|rpa|workflow\s+automation|n8n|zapier|android|ios|flutter|kotlin"
    r")\b",
    re.IGNORECASE,
)


@dataclass(slots=True)
class FilterResult:
    matches: bool
    is_relevant_it: bool
    mca_eligibility: str
    reasons: list[str] = field(default_factory=list)


def check_mca_eligibility(text: str) -> str:
    if not text:
        return "Unspecified"
    if MCA_EXPLICIT_EXCL_RE.search(text):
        return "Restricted"
    if MCA_POSITIVE_RE.search(text):
        return "Eligible"
    if MCA_NEGATIVE_RE.search(text):
        return "Restricted"
    return "Unspecified"


def check_it_relevance(
    item: ParsedInternship,
    *,
    extra_excluded_keywords: list[str] | None = None,
) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    title = item.role.strip()
    full_text = item.combined_text

    if extra_excluded_keywords:
        title_low = title.lower()
        for kw in extra_excluded_keywords:
            clean = kw.strip().lower()
            if clean and clean in title_low:
                reasons.append(f"Matches excluded keyword in title: '{clean}'")
                return False, reasons

    if NON_IT_TITLE_RE.search(title):
        if not STRONG_SOFTWARE_TITLE_RE.search(title):
            reasons.append("Non-IT role title")
            return False, reasons
        if re.search(
            r"\b(?:digital\s+marketing|seo|enclosures?|aesthetics|vlsi|civil|mechanical|sales|hr\b|account(?:s|ing))\b",
            title,
            re.IGNORECASE,
        ):
            reasons.append("Excluded non-software role title")
            return False, reasons

    if HARDWARE_ONLY_TITLE_RE.search(title) and not STRONG_SOFTWARE_TITLE_RE.search(title):
        hits = {m.group(0).lower() for m in SOFTWARE_COMPANION_RE.finditer(full_text)}
        if len(hits) < 2:
            reasons.append("Hardware/robotics role without strong software focus")
            return False, reasons

    title_has_it = bool(IT_RELEVANCE_TERMS_RE.search(title))
    skill_text = " ".join(item.required_skills + item.tags)
    skill_hits = {m.group(0).lower() for m in IT_RELEVANCE_TERMS_RE.finditer(skill_text)}
    body_hits = {m.group(0).lower() for m in IT_RELEVANCE_TERMS_RE.finditer(full_text)}

    if title_has_it or len(skill_hits) >= 2 or len(body_hits) >= 3:
        return True, reasons

    reasons.append("Not clearly relevant to software or IT")
    return False, reasons


def evaluate_filters(
    item: ParsedInternship,
    *,
    today: date,
    include_stipend_free: bool = False,
    excluded_keywords: list[str] | None = None,
) -> FilterResult:
    reasons: list[str] = []

    itype = item.internship_type.strip().lower()
    fee_num = parse_numeric_amount(item.fee)
    allowed_types = {"free", "stipend"} if include_stipend_free else {"free"}
    if itype not in allowed_types:
        reasons.append(f"Type is '{item.internship_type or 'Unknown'}' (requires Free)")
    if fee_num is not None and fee_num > 0:
        reasons.append(f"Charges a fee ({item.fee})")

    if item.internship_mode.strip().lower() != "remote":
        reasons.append(f"Mode is '{item.internship_mode or 'Unknown'}' (requires Remote)")

    status_low = (item.company_status_label or "").strip().lower()
    if item.is_closed_or_removed or status_low in {"closed", "removed", "suspended"}:
        reasons.append("Listing is closed or removed")

    if item.deadline is not None and item.deadline < today:
        reasons.append(f"Deadline expired ({item.deadline.strftime('%d/%m/%Y')})")

    mca_status = check_mca_eligibility(item.combined_text)
    if mca_status == "Restricted":
        reasons.append("Eligibility explicitly excludes MCA / restricts to UG only")

    is_relevant_it, it_reasons = check_it_relevance(item, extra_excluded_keywords=excluded_keywords)
    if not is_relevant_it:
        reasons.extend(it_reasons)

    return FilterResult(
        matches=len(reasons) == 0,
        is_relevant_it=is_relevant_it,
        mca_eligibility=mca_status,
        reasons=reasons,
    )
