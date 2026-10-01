import imaplib
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, ClassVar

import pytest
from sqlmodel import Session, select

from jobfinder.models import Job, JobListing, RemotePolicy, SalaryPeriod
from jobfinder.pipeline.ingest import run_ingest
from jobfinder.sources.base import SearchQuery, SourceError
from jobfinder.sources.email_alerts import (
    AlertJob,
    ParsedEmail,
    board_for_sender,
    job_link,
    parse_email,
    parse_html,
)
from jobfinder.sources.email_source import (
    EmailAlertSource,
    ImapMailbox,
    imap_date,
    jobs_from_emails,
    quote_folder,
)
from tests.conftest import FIXTURES, FakeGeocoder

EMAILS = FIXTURES / "emails"


def _eml(name: str) -> bytes:
    return (EMAILS / name).read_bytes()


# --- Parsing ------------------------------------------------------------------------------


def test_linkedin_html_alert() -> None:
    parsed = parse_email(_eml("linkedin_alert.eml"))

    assert parsed.board == "linkedin"
    assert parsed.received_at == datetime(2026, 9, 29, 6, 30, tzinfo=UTC)
    assert [(j.job_id, j.title, j.company, j.location) for j in parsed.jobs] == [
        (
            "4012345678",
            "Senior Python Developer",
            "Acme Fintech",
            "London, England, United Kingdom (Hybrid)",
        ),
        (
            "4087654321",
            "Backend Engineer (Python)",
            "Paylane",
            "Marlborough, England, United Kingdom (On-site)",
        ),
        ("4011111111", "Python Engineer", "Globex", "United Kingdom (Remote)"),
    ]
    # Tracking parameters stripped; footer text ("Jo Bloggs, Swindon") not attached to a job.
    assert parsed.jobs[0].url == "https://www.linkedin.com/jobs/view/4012345678/"
    assert all(job.snippet == "" for job in parsed.jobs)


def test_indeed_html_alert() -> None:
    parsed = parse_email(_eml("indeed_alert.eml"))

    assert parsed.board == "indeed"
    assert [(j.job_id, j.title, j.company, j.location, j.snippet) for j in parsed.jobs] == [
        (
            "1a2b3c4d5e6f7a8b",
            "Python Developer",
            "Wessex Software Ltd",
            "Swindon",
            "£45,000 - £55,000 a year",
        ),
        (
            "9f8e7d6c5b4a3210",
            "Software Engineer",
            "Chippenham Analytics",
            "Wootton Bassett",
            "Hybrid remote",
        ),
    ]  # the sponsored "pagead" link has no job key and is skipped
    assert parsed.jobs[0].url == "https://uk.indeed.com/viewjob?jk=1a2b3c4d5e6f7a8b"


def test_plain_text_alert() -> None:
    parsed = parse_email(_eml("linkedin_plain.eml"))

    assert [(j.title, j.company, j.location) for j in parsed.jobs] == [
        ("Senior Python Developer", "Acme Fintech", "London, England, United Kingdom"),
        ("Data Engineer", "Paylane", None),
    ]


@pytest.mark.parametrize(
    ("card", "company", "location", "snippet"),
    [
        pytest.param(
            "<p>Acme &middot; London (Hybrid)</p><p>&pound;60K/yr - &pound;70K/yr</p>",
            "Acme",
            "London (Hybrid)",
            "£60K/yr - £70K/yr",
            id="dot-separated line plus salary",
        ),
        pytest.param(
            "<p>Smith - Jones Ltd</p><p>Leeds</p>",
            "Smith - Jones Ltd",
            "Leeds",
            "",
            id="hyphen in company name kept when location follows",
        ),
        pytest.param("<p>Acme - Swindon</p>", "Acme", "Swindon", "", id="hyphen as last line"),
    ],
)
def test_card_company_and_location(card: str, company: str, location: str, snippet: str) -> None:
    html = f'<a href="https://www.linkedin.com/comm/jobs/view/4012345678/">Dev</a>{card}'

    (job,) = parse_html("linkedin", html, datetime(2026, 9, 29, tzinfo=UTC))

    assert (job.company, job.location, job.snippet) == (company, location, snippet)


def test_other_senders_are_ignored() -> None:
    parsed = parse_email(_eml("newsletter.eml"))
    assert (parsed.board, parsed.jobs) == (None, [])


@pytest.mark.parametrize(
    ("sender", "board"),
    [
        ("LinkedIn Job Alerts <jobalerts-noreply@linkedin.com>", "linkedin"),
        ("jobs-noreply@linkedin.com", "linkedin"),
        ("Indeed <alert@indeed.com>", "indeed"),
        ("donotreply@match.indeed.com", "indeed"),
        ("Indeed <noreply@indeedemail.com>", "indeed"),
        ("phish@notlinkedin.com", None),
        ("linkedin.com@evil.example", None),
    ],
)
def test_board_for_sender(sender: str, board: str | None) -> None:
    assert board_for_sender(sender) == board


@pytest.mark.parametrize(
    ("board", "href", "expected"),
    [
        (
            "linkedin",
            "https://www.linkedin.com/comm/jobs/view/4012345678/?trk=x",
            ("4012345678", "https://www.linkedin.com/jobs/view/4012345678/"),
        ),
        (
            "linkedin",
            "https://www.linkedin.com/jobs/view/dev-at-acme-4012345678",
            ("4012345678", "https://www.linkedin.com/jobs/view/4012345678/"),
        ),
        ("linkedin", "https://www.linkedin.com/comm/jobs/search?keywords=x", None),
        (
            "indeed",
            "https://uk.indeed.com/rc/clk/dl?jk=1a2b3c4d5e6f7a8b&from=ja",
            ("1a2b3c4d5e6f7a8b", "https://uk.indeed.com/viewjob?jk=1a2b3c4d5e6f7a8b"),
        ),
        ("indeed", "https://uk.indeed.com/pagead/clk?mo=r&ad=abc", None),
        ("indeed", "https://example.com/?jk=1a2b3c4d5e6f7a8b", None),
    ],
)
def test_job_link(board: str, href: str, expected: tuple[str, str] | None) -> None:
    assert job_link(board, href) == expected


def test_jobs_from_emails_deduplicates_and_respects_since() -> None:
    old, new = datetime(2026, 9, 20, tzinfo=UTC), datetime(2026, 9, 29, tzinfo=UTC)

    def alert(received: datetime, *ids: str) -> ParsedEmail:
        jobs = [AlertJob("linkedin", i, f"u{i}", f"T{i}", "C", None, "", received) for i in ids]
        return ParsedEmail("linkedin", "s", received, jobs)

    raws = jobs_from_emails(
        [alert(old, "1"), alert(new, "1", "2"), alert(new - timedelta(hours=1), "2")],
        since=datetime(2026, 9, 25, tzinfo=UTC),
    )

    assert sorted((r.source_id, r.posted_at) for r in raws) == [("1", new), ("2", new)]


# --- Source + pipeline ----------------------------------------------------------------------


class FakeMailbox:
    def __init__(self, messages: list[bytes]) -> None:
        self.messages = messages
        self.since: date | None = None

    async def fetch_since(self, since: date) -> list[bytes]:
        self.since = since
        return self.messages


@pytest.mark.anyio
async def test_alert_jobs_flow_through_the_pipeline(session: Session) -> None:
    mailbox = FakeMailbox(
        [_eml(n) for n in ("linkedin_alert.eml", "indeed_alert.eml", "newsletter.eml")]
    )
    source = EmailAlertSource(mailbox)
    since = datetime(2026, 9, 25, tzinfo=UTC)

    run = await run_ingest(
        session,
        source,
        SearchQuery(keywords="ignored"),
        since,
        geocoder=FakeGeocoder(),
        trigger="test",
        search="alerts",
    )

    assert mailbox.since == date(2026, 9, 25)
    assert (run.status, run.new) == ("succeeded", 5)
    assert {listing.source for listing in session.exec(select(JobListing))} == {
        "linkedin",
        "indeed",
    }
    indeed = session.exec(select(Job).where(Job.source_id == "1a2b3c4d5e6f7a8b")).one()
    # The salary snippet is picked up by normalisation.
    assert (indeed.salary_annual_min, indeed.salary_annual_max) == (45_000, 55_000)
    assert indeed.salary_period is SalaryPeriod.annual
    linkedin = session.exec(select(Job).where(Job.source_id == "4012345678")).one()
    assert linkedin.remote_policy is RemotePolicy.hybrid  # from "(Hybrid)" in the location
    assert linkedin.url == "https://www.linkedin.com/jobs/view/4012345678/"


# --- IMAP ----------------------------------------------------------------------------------


class FakeImap:
    instances: ClassVar[list["FakeImap"]] = []

    def __init__(self, host: str, port: int, timeout: float) -> None:
        self.calls: list[tuple[Any, ...]] = [("connect", host, port)]
        FakeImap.instances.append(self)

    def __enter__(self) -> "FakeImap":
        return self

    def __exit__(self, *exc: object) -> None:
        self.calls.append(("logout",))

    def login(self, user: str, password: str) -> tuple[str, list[bytes]]:
        if password == "wrong":
            raise imaplib.IMAP4.error("[AUTHENTICATIONFAILED] Invalid credentials")
        self.calls.append(("login", user))
        return "OK", [b""]

    def select(self, mailbox: str, readonly: bool = False) -> tuple[str, list[bytes]]:
        self.calls.append(("select", mailbox, readonly))
        return ("OK", [b"2"]) if mailbox == '"Job Alerts"' else ("NO", [b"missing"])

    def search(self, charset: Any, *criteria: str) -> tuple[str, list[bytes]]:
        self.calls.append(("search", *criteria))
        return "OK", [b"1 2"]

    def fetch(self, message_set: str, parts: str) -> tuple[str, list[Any]]:
        self.calls.append(("fetch", message_set, parts))
        return "OK", [(b"1 (BODY[] {3}", f"raw{message_set}".encode()), b")"]


@pytest.fixture
def fake_imap(monkeypatch: pytest.MonkeyPatch) -> type[FakeImap]:
    FakeImap.instances = []
    monkeypatch.setattr(imaplib, "IMAP4_SSL", FakeImap)
    return FakeImap


@pytest.mark.anyio
async def test_imap_mailbox_is_read_only(fake_imap: type[FakeImap]) -> None:
    mailbox = ImapMailbox("imap.example.com", 993, "jo@example.com", "app-pass", "Job Alerts")

    messages = await mailbox.fetch_since(date(2026, 9, 5))

    assert messages == [b"raw1", b"raw2"]
    calls = fake_imap.instances[0].calls
    assert ("select", '"Job Alerts"', True) in calls  # read-only
    assert ("search", "SINCE", "05-Sep-2026") in calls
    assert ("fetch", "1", "(BODY.PEEK[])") in calls  # PEEK: doesn't mark as read


@pytest.mark.anyio
async def test_imap_errors_become_safe_source_errors(fake_imap: type[FakeImap]) -> None:
    with pytest.raises(SourceError) as wrong_password:
        await ImapMailbox("h", 993, "u", "wrong", "Job Alerts").fetch_since(date(2026, 9, 1))
    assert "Invalid credentials" in str(wrong_password.value)
    assert "wrong" not in str(wrong_password.value).replace("Invalid", "")

    with pytest.raises(SourceError, match="folder 'Nope' not found"):
        await ImapMailbox("h", 993, "u", "p", "Nope").fetch_since(date(2026, 9, 1))


def test_imap_helpers() -> None:
    assert imap_date(date(2026, 1, 3)) == "03-Jan-2026"
    assert quote_folder('Jobs/"Alerts"') == '"Jobs/\\"Alerts\\""'


def test_fixtures_are_synthetic() -> None:
    # Guard: fixtures must never contain a real mailbox's personal data.
    for path in Path(EMAILS).glob("*.eml"):
        text = path.read_text(encoding="utf-8")
        assert "example.com" in text, path.name


def test_manually_forwarded_alert_is_recognised() -> None:
    # Real case: alerts forwarded from Outlook to Gmail arrive "From" the user, with the
    # original LinkedIn sender quoted in the body.
    parsed = parse_email(_eml("linkedin_forwarded.eml"))

    assert parsed.board == "linkedin"
    assert [(j.title, j.company, j.location, j.snippet) for j in parsed.jobs] == [
        ("Java Developer", "Acme", "London (Hybrid)", ""),
        (".NET Engineer", "Trainline", "London (Hybrid)", ""),  # "1 company alum" is noise
        (
            "Back End Developer",
            "RevTech",
            "London Area, United Kingdom (Hybrid)",
            "£70K-£80K / year",
        ),
    ]


def test_forwarded_mail_from_other_senders_is_still_ignored() -> None:
    raw = (
        b"From: jo@example.com\r\nSubject: Fw: lunch\r\nDate: Thu, 01 Oct 2026 12:00:00 +0000\r\n"
        b"Content-Type: text/plain\r\n\r\n----\r\nFrom: Friend <friend@example.com>\r\n"
        b"Lunch? https://www.linkedin.com/jobs/view/4012345678/\r\n"
    )
    assert parse_email(raw).board is None
