"""Job-alert emails from LinkedIn and Indeed: the legitimate route to both boards.

You set up saved-search alerts on LinkedIn and Indeed and route them to a mail folder
(e.g. a Gmail label). This module parses each alert's job cards (title, company, location,
link). It never fetches or scrapes the job pages: you open those from the dashboard.

Parsing is layout-agnostic. Both senders redesign their emails often, so instead of
relying on HTML structure we find job links by URL pattern (LinkedIn /jobs/view/<id>,
Indeed jk=<id>) and read the card text in document order: title, then company, then
location, then any extra snippet such as salary.
"""

import email
import email.policy
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import parseaddr, parsedate_to_datetime
from html.parser import HTMLParser
from typing import ClassVar
from urllib.parse import parse_qs, urlparse

LINKEDIN_DOMAINS = ("linkedin.com",)
INDEED_DOMAINS = ("indeed.com", "indeedemail.com")

_LINKEDIN_JOB = re.compile(r"linkedin\.com/(?:comm/)?jobs/view/(?:[\w-]*?-)?(\d{6,})", re.I)

# Card text that isn't title, company or location.
_NOISE = re.compile(
    r"^(?:easy apply|easily apply|apply now|apply|view job|view|new|promoted|"
    r"actively recruiting|be an early applicant|responsive employer|urgently needed|"
    r"hiring multiple candidates|see (?:all|more) jobs.*|"
    r"\d+ (?:company |school )?(?:connection|alum)\w*.*|"
    r"\d+ applicants?|[·•|-])$",
    re.I,
)
_TITLE_NOISE = re.compile(r"^(?:view job|apply now|see job|view|apply)$", re.I)


@dataclass(frozen=True)
class AlertJob:
    board: str  # "linkedin" | "indeed"
    job_id: str
    url: str
    title: str
    company: str
    location: str | None
    snippet: str  # extra card text (salary, "Remote", ...), may be empty
    received_at: datetime


def board_for_sender(sender: str) -> str | None:
    domain = parseaddr(sender)[1].rpartition("@")[2].lower()
    if any(domain == d or domain.endswith(f".{d}") for d in LINKEDIN_DOMAINS):
        return "linkedin"
    if any(domain == d or domain.endswith(f".{d}") for d in INDEED_DOMAINS):
        return "indeed"
    return None


def job_link(board: str, href: str) -> tuple[str, str] | None:
    """(job id, canonical URL without tracking) for a job link, else None."""
    if board == "linkedin":
        match = _LINKEDIN_JOB.search(href)
        if match:
            job_id = match[1]
            return job_id, f"https://www.linkedin.com/jobs/view/{job_id}/"
        return None
    parsed = urlparse(href)
    if "indeed." not in parsed.netloc.lower():
        return None
    jk = parse_qs(parsed.query).get("jk", [""])[0]
    if re.fullmatch(r"[0-9a-f]{10,20}", jk):
        host = (
            parsed.netloc.lower()
            if parsed.netloc.lower().endswith("indeed.com")
            else "uk.indeed.com"
        )
        return jk, f"https://{host}/viewjob?jk={jk}"
    return None  # sponsored "pagead" links carry no stable job key


class _CardText(HTMLParser):
    """Text runs in document order, each tagged with the href of the enclosing <a>."""

    _BREAKS: ClassVar[frozenset[str]] = frozenset(
        {"p", "div", "br", "td", "tr", "li", "h1", "h2", "h3", "h4", "span", "table", "a"}
    )

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.runs: list[tuple[str | None, str]] = []
        self._href: list[str | None] = []
        self._buffer: list[str] = []
        self._skip = 0

    def _flush(self) -> None:
        text = " ".join("".join(self._buffer).split())
        if text:
            self.runs.append((self._href[-1] if self._href else None, text))
        self._buffer = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("style", "script", "head", "title"):
            self._skip += 1
        if tag in self._BREAKS:
            self._flush()
        if tag == "a":
            self._href.append(dict(attrs).get("href"))

    def handle_endtag(self, tag: str) -> None:
        if tag in ("style", "script", "head", "title"):
            self._skip = max(0, self._skip - 1)
        if tag in self._BREAKS:
            self._flush()
        if tag == "a" and self._href:
            self._href.pop()

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self._buffer.append(data)

    def close(self) -> None:
        super().close()
        self._flush()


def _split_company_location(rest: list[str]) -> list[str]:
    """LinkedIn writes "Acme · London (Hybrid)" on one line; Indeed sometimes "Acme - Swindon".

    A middle dot always separates company from location. A hyphen only does when it's the
    card's last line, since company names can contain hyphens ("Smith - Jones Ltd").
    """
    first = rest[0]
    separators = (" · ", " • ", " - ") if len(rest) == 1 else (" · ", " • ")
    for separator in separators:
        if separator in first:
            company, _, location = first.partition(separator)
            return [company.strip(), location.strip(), *rest[1:]]
    return rest


def parse_html(board: str, html: str, received_at: datetime) -> list[AlertJob]:
    parser = _CardText()
    parser.feed(html)
    parser.close()

    # Group card text by job, in order of first appearance. A run belongs to the job whose
    # link encloses it, or (outside any link) to the most recent job seen.
    order: list[str] = []
    urls: dict[str, str] = {}
    texts: dict[str, list[str]] = {}
    current: str | None = None
    for href, text in parser.runs:
        link = job_link(board, href) if href else None
        if link is not None:
            current = link[0]
            if current not in texts:
                order.append(current)
                urls[current] = link[1]
                texts[current] = []
        elif href:
            current = None  # some other link ("See all jobs", unsubscribe): ends the card
            continue
        if current is not None and not _NOISE.match(text) and text not in texts[current]:
            texts[current].append(text)

    jobs = []
    for job_id in order:
        parts = [t for t in texts[job_id] if not _TITLE_NOISE.match(t)]
        if len(parts) < 2:
            continue  # no title + company: probably a logo-only or footer link
        title, rest = parts[0], _split_company_location(parts[1:])
        jobs.append(
            AlertJob(
                board=board,
                job_id=job_id,
                url=urls[job_id],
                title=title,
                company=rest[0],
                location=rest[1] if len(rest) > 1 else None,
                snippet=" · ".join(rest[2:]),
                received_at=received_at,
            )
        )
    return jobs


_URL = re.compile(r"https?://\S+")


def parse_plain(board: str, text: str, received_at: datetime) -> list[AlertJob]:
    """Fallback for text-only alerts: the lines before each job URL are title, company,
    location (LinkedIn's text part looks like that)."""
    lines = [line.strip() for line in text.splitlines()]
    jobs: dict[str, AlertJob] = {}
    for index, line in enumerate(lines):
        for url in _URL.findall(line):
            link = job_link(board, url.rstrip(">)"))
            if link is None or link[0] in jobs:
                continue
            # Walk up to the blank line that separates cards, keeping up to 3 text lines.
            block: list[str] = []
            for previous in reversed(lines[:index]):
                if not previous or len(block) == 3:
                    break
                if not _NOISE.match(previous) and not _URL.search(previous):
                    block.insert(0, previous)
            if len(block) < 2:
                continue
            title, company, *location = block
            jobs[link[0]] = AlertJob(
                board=board,
                job_id=link[0],
                url=link[1],
                title=title,
                company=company,
                location=location[0] if location else None,
                snippet="",
                received_at=received_at,
            )
    return list(jobs.values())


@dataclass(frozen=True)
class ParsedEmail:
    board: str | None
    subject: str
    received_at: datetime
    jobs: list[AlertJob]


# Header lines of a forwarded message quoted in the body: Outlook's "From: LinkedIn Job
# Alerts <jobalerts-noreply@linkedin.com>", Gmail's "From: LinkedIn <...>", optionally in bold.
_FORWARDED_FROM = re.compile(r"^\W*From:\W*(.+)$", re.I | re.M)


def _body_text(message: EmailMessage) -> str:
    plain = message.get_body(preferencelist=("plain",))
    if plain is not None:
        return str(plain.get_content())
    html = message.get_body(preferencelist=("html",))
    if html is None:
        return ""
    parser = _CardText()
    parser.feed(str(html.get_content()))
    parser.close()
    return "\n".join(text for _, text in parser.runs)


def forwarded_board(message: EmailMessage) -> str | None:
    """Board of a manually forwarded alert ("Fw: ..."), from the quoted original sender.
    Only the first few quoted headers count, so a stray mention deeper in the text doesn't."""
    for match in list(_FORWARDED_FROM.finditer(_body_text(message)))[:3]:
        board = board_for_sender(match[1].strip())
        if board is not None:
            return board
    return None


def parse_email(raw: bytes) -> ParsedEmail:
    message = email.message_from_bytes(raw, policy=email.policy.default)
    assert isinstance(message, EmailMessage)
    board = board_for_sender(str(message.get("From", ""))) or forwarded_board(message)
    try:
        received_at = parsedate_to_datetime(str(message.get("Date"))).astimezone(UTC)
    except (TypeError, ValueError):
        received_at = datetime.now(UTC)
    subject = str(message.get("Subject", ""))
    if board is None:
        return ParsedEmail(None, subject, received_at, [])

    html_part = message.get_body(preferencelist=("html",))
    if html_part is not None:
        jobs = parse_html(board, str(html_part.get_content()), received_at)
        if jobs:
            return ParsedEmail(board, subject, received_at, jobs)
    text_part = message.get_body(preferencelist=("plain",))
    jobs = parse_plain(board, str(text_part.get_content()), received_at) if text_part else []
    return ParsedEmail(board, subject, received_at, jobs)
