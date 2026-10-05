"""Application aids: a requirements checklist and cover-letter pointers.

Everything here works without an LLM. When LLM extraction ran, its key_requirements are
used as the checklist; otherwise requirements come from the advert's own "requirements"
section. An optional LLM cover-letter plan is generated on request (see generate_plan).
"""

import re
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from jobfinder.enrichment.schemas import JobExtraction
from jobfinder.models import Company, IR35Status, Job

MAX_REQUIREMENTS = 10

# Built with chr() to keep the source ASCII: straight or curly apostrophe; bullet glyphs
# (bullet, middle dot, black circle, small square, en dash) plus "-" and "*".
_APOS = "['" + chr(0x2019) + "]"
_BULLETS = re.escape("-*" + "".join(map(chr, (0x2022, 0x00B7, 0x25CF, 0x25AA, 0x2013))))

# Headings are classified by keywords anywhere in them, because real adverts phrase them
# every which way ("Job requirements:", "What experience does the engineer need?", "We need
# the developer to have..."). "Other" wins, so "Desirable experience" isn't a requirement.
_REQUIREMENT_WORDS = re.compile(
    r"requir|looking\s+for|\bneeds?\b|must[\s-]haves?|essential|skills|qualification|"
    rf"experience|about\s+you|ideally|someone\s+who|you{_APOS}?ll\s+have|you\s+will\s+have|"
    r"you\s+have|\bbring\b|interested\s+in|ideal\s+candidate|who\s+you\s+are|criteria",
    re.I,
)
_OTHER_WORDS = re.compile(
    r"benefit|we\s+offer|perks|responsibilit|day[\s-]to[\s-]day|"
    rf"you{_APOS}?ll\s+be\s+doing|you\s+will\s+be\s+doing|you\s+will:|duties|programme|course|"
    r"salary|desirable|nice[\s-]to[\s-]have|would\s+be\s+nice|bonus|\bplus\b|"
    r"about\s+(?:us|the\s+(?:role|company|team))|why\s+join|how\s+to\s+apply|"
    r"additional\s+information|package",
    re.I,
)
_BULLET = re.compile(rf"^\s*(?:[{_BULLETS}]|\d+[.)])\s+(.+)$")
_BARE_BULLET = re.compile(rf"^\s*[{_BULLETS}]\s*$")  # glyph alone; the item is on the next line
_ELLIPSIS = chr(0x2026)


def _is_heading(text: str) -> bool:
    """A short line that introduces a list: ends in ":", "?" or an ellipsis, or is a few
    words without a full stop ("Requirements", "About you")."""
    if len(text) > 90:
        return False
    if text.endswith((":", "?", "...")) or text.rstrip(".").endswith(_ELLIPSIS):
        return True
    return len(text.split()) <= 5 and not text.endswith(".")


def requirements_from_advert(description: str) -> list[str]:
    """Bullet points under a requirements-style heading, up to MAX_REQUIREMENTS."""
    found: list[str] = []
    in_section = False
    pending_bullet = False
    for line in description.splitlines():
        text = line.strip()
        if not text:
            continue
        if _BARE_BULLET.match(text):
            pending_bullet = True
            continue
        bullet = _BULLET.match(text)
        body = bullet[1] if bullet else (text if pending_bullet else None)
        pending_bullet = False
        if body is None:
            if _is_heading(text):
                in_section = not _OTHER_WORDS.search(text) and bool(_REQUIREMENT_WORDS.search(text))
            continue  # paragraph text: keep the current section
        if in_section:
            item = " ".join(body.split()).rstrip(";.")
            if 3 <= len(item) <= 200 and item not in found:
                found.append(item)
        if len(found) >= MAX_REQUIREMENTS:
            break
    return found


# Page furniture copied along with a LinkedIn or Indeed advert.
_PASTE_NOISE = re.compile(r"^(?:show (?:less|more)|see (?:less|more)|\W*more)$", re.I)


def tidy_pasted_advert(text: str) -> str:
    """Normalise pasted advert text: line endings, trailing spaces, runs of blank lines,
    and "Show less"/"...more" lines from the job page."""
    lines = [
        line.rstrip()
        for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        if not _PASTE_NOISE.match(line.strip())
    ]
    tidied = re.sub(r"\n{3,}", "\n\n", "\n".join(lines))
    return tidied.strip()


@dataclass(frozen=True)
class Requirement:
    text: str
    met: bool


def requirements(job: Job) -> tuple[list[Requirement], Literal["llm", "advert", "none"]]:
    if job.llm_extraction:
        items = JobExtraction.model_validate(job.llm_extraction).key_requirements
        source: Literal["llm", "advert", "none"] = "llm"
    else:
        items = requirements_from_advert(job.advert_text)
        source = "advert" if items else "none"
    checks = job.requirement_checks or {}
    return [Requirement(text, checks.get(text, False)) for text in items[:MAX_REQUIREMENTS]], source


@dataclass(frozen=True)
class Pointer:
    kind: Literal["strength", "gap", "company", "practical"]
    text: str


def pointers(
    job: Job,
    reqs: list[Requirement],
    wanted_tech: list[str],
    company: Company | None,
) -> list[Pointer]:
    """Deterministic cover-letter pointers: what to lead with, what to address, what to ask."""
    result: list[Pointer] = []
    if company is not None and company.is_recruiter:
        result.append(
            Pointer(
                "practical",
                "This is an agency posting: ask who the client is before "
                "tailoring your letter, and check you haven't applied directly.",
            )
        )

    matched_tech = [tech for tech in job.tech_stack if tech in wanted_tech]
    if matched_tech:
        result.append(
            Pointer(
                "strength",
                f"Lead with your {', '.join(matched_tech[:3])} experience: "
                "the advert asks for it and it's what you want to work with.",
            )
        )
    for req in [r for r in reqs if r.met][:3]:
        result.append(
            Pointer("strength", f"Give one concrete example (what, scale, result) for: {req.text}")
        )
    for req in [r for r in reqs if not r.met][:2]:
        result.append(
            Pointer(
                "gap",
                f"Not ticked yet: {req.text}. Show adjacent experience or "
                "how you'd close the gap quickly, rather than ignoring it.",
            )
        )

    if company is not None and not company.is_recruiter:
        if company.summary:
            result.append(
                Pointer(
                    "company",
                    f"Show you know what {company.name} does: {company.summary.split('.')[0]}.",
                )
            )
        elif company.incorporated_on is not None:
            result.append(
                Pointer(
                    "company",
                    f"{company.name} was founded in "
                    f"{company.incorporated_on.year}: pitch to its stage "
                    "(start-up pace vs established scale).",
                )
            )
    if job.ir35 is IR35Status.inside:
        result.append(
            Pointer(
                "practical",
                "Inside IR35: confirm the day rate works for you via "
                "an umbrella company before applying.",
            )
        )
    return result


# --- Optional LLM cover-letter plan ------------------------------------------------------------

PLAN_PROMPT_VERSION = "cover-v1"
PLAN_SYSTEM = """You help a UK software developer plan a cover letter for one specific job. \
Use only the candidate profile and the advert provided; never invent experience the profile \
doesn't mention. Where the profile lacks something the advert wants, say how to address it \
honestly. Be specific to this employer and role, and avoid generic phrases.

- opening: one or two sentences the candidate could open with, tied to this role.
- points: up to 6 short points, each linking one requirement from the advert to specific \
evidence from the profile.
- gaps: up to 3 requirements the profile doesn't clearly cover, with a suggested honest framing.
- questions_to_ask: up to 3 thoughtful questions for the interviewer or recruiter."""


class CoverLetterPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    opening: str
    points: list[str] = Field(description="Requirement linked to the candidate's evidence")
    gaps: list[str]
    questions_to_ask: list[str]


def plan_prompt(job: Job, profile: str, reqs: list[Requirement]) -> str:
    ticked = [r.text for r in reqs if r.met]
    return (
        f"Candidate profile:\n{profile.strip()}\n\n"
        f"Requirements the candidate says they meet: {'; '.join(ticked) or 'none ticked'}\n\n"
        f"Job: {job.title} at {job.company_name}\n\nAdvert:\n{job.advert_text}"
    )
