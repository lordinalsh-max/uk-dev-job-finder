import pytest

from jobfinder.models import RemotePolicy, SalaryPeriod
from jobfinder.pipeline.normalise import (
    Salary,
    annualise,
    broaden_location,
    clean_location,
    company_key,
    dedupe_hash,
    detect_remote_policy,
    html_to_text,
    infer_salary_period,
    parse_salary_text,
    resolve_salary,
    title_key,
)

A = SalaryPeriod.annual
D = SalaryPeriod.daily
H = SalaryPeriod.hourly
U = SalaryPeriod.unknown


@pytest.mark.parametrize(
    ("html", "expected"),
    [
        ("<p>One</p><p>Two</p>", "One\n\nTwo"),
        ("<ul><li>FastAPI</li><li>AWS</li></ul>", "• FastAPI\n\n• AWS"),
        ("AWS &amp; Terraform&hellip;", "AWS & Terraform…"),
        ("Senior <strong>Python</strong> Developer", "Senior Python Developer"),
        ("line<br>break", "line\nbreak"),
        ("  plain   text  ", "plain text"),
        ("", ""),
    ],
)
def test_html_to_text(html: str, expected: str) -> None:
    assert html_to_text(html) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("£500 - £600 per day", (500, 600, D)),
        ("£500-600 p/d outside IR35", (500, 600, D)),
        ("Rate: £550/day", (550, 550, D)),
        ("£55k - £65k", (55_000, 65_000, U)),
        ("£55-65k + benefits", (55_000, 65_000, U)),
        ("£60,000 to £70,000 per annum", (60_000, 70_000, A)),
        ("Salary £75,000 pa", (75_000, 75_000, A)),
        ("up to £85k", (None, 85_000, U)),
        ("£45 per hour", (45, 45, H)),
        ("Series A: raised £1 million. £500 a day", (500, 500, D)),
        ("Competitive salary", None),
    ],
)
def test_parse_salary_text(
    text: str, expected: tuple[float | None, float, SalaryPeriod] | None
) -> None:
    parsed = parse_salary_text(text)
    if expected is None:
        assert parsed is None
    else:
        assert parsed is not None
        assert (parsed.min, parsed.max, parsed.period) == expected


@pytest.mark.parametrize(
    ("amount", "expected"), [(45, H), (199, H), (200, D), (650, D), (1999, D), (45_000, A)]
)
def test_infer_salary_period(amount: float, expected: SalaryPeriod) -> None:
    assert infer_salary_period(amount) is expected


def test_annualise() -> None:
    assert annualise(500, D) == 110_000
    assert annualise(40, H) == 66_000
    assert annualise(70_000, A) == 70_000
    assert annualise(None, A) is None
    assert annualise(500, U) is None


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        pytest.param(
            (75_000, 90_000, A, ""),
            Salary(75_000, 90_000, A, 75_000, 90_000),
            id="annual as given",
        ),
        pytest.param(
            (500, 600, D, ""),
            Salary(500, 600, D, 110_000, 132_000),
            id="day rate annualised, raw kept",
        ),
        pytest.param(
            (500, 600, U, "Great contract, apply now"),
            Salary(500, 600, D, 110_000, 132_000),
            id="unknown period inferred from magnitude",
        ),
        pytest.param(
            (60, 60, U, "£60 per hour inside IR35"),
            Salary(60, 60, H, 99_000, 99_000),
            id="unknown period taken from text",
        ),
        pytest.param(
            (None, None, U, "Paying £550 - £650 per day"),
            Salary(550, 650, D, 121_000, 143_000),
            id="missing salary parsed from text",
        ),
        pytest.param(
            (None, None, U, "Competitive salary + benefits"),
            Salary(None, None, U, None, None),
            id="no salary given",
        ),
        pytest.param(
            (None, 85_000, A, ""),
            Salary(None, 85_000, A, None, 85_000),
            id="max only",
        ),
        pytest.param(
            (0, 60_000, A, ""),
            Salary(None, 60_000, A, None, 60_000),
            id="zero minimum means unstated (real Reed data)",
        ),
        pytest.param(
            (0, 0, U, "Competitive"),
            Salary(None, None, U, None, None),
            id="all zeros means no salary",
        ),
    ],
)
def test_resolve_salary(
    args: tuple[float | None, float | None, SalaryPeriod, str], expected: Salary
) -> None:
    assert resolve_salary(*args) == expected


@pytest.mark.parametrize(
    ("title", "location", "description", "expected"),
    [
        ("Python Developer", "London (hybrid)", "", RemotePolicy.hybrid),
        ("Python Developer", "Remote UK only", "", RemotePolicy.remote),
        ("Fully Remote Backend Engineer", "UK", "", RemotePolicy.remote),
        ("Engineer", "Leeds", "Work from home with occasional travel", RemotePolicy.remote),
        ("Engineer", "Leeds", "3 days a week in the office", RemotePolicy.hybrid),
        ("Engineer", "Leeds", "2-3 days in office, rest WFH", RemotePolicy.hybrid),
        ("Engineer", "Leeds", "5 days a week in the office", RemotePolicy.onsite),
        ("Engineer", "Leeds", "This is not a remote role.", RemotePolicy.onsite),
        ("Engineer", "Leeds", "Office-based in Leeds", RemotePolicy.onsite),
        ("Engineer (On-site)", "Leeds", "", RemotePolicy.onsite),
        ("Engineer", "Leeds", "Great benefits and a pension", RemotePolicy.unknown),
        # Headline beats description boilerplate.
        ("Engineer (Hybrid)", "Leeds", "We are a remote-first company", RemotePolicy.hybrid),
    ],
)
def test_detect_remote_policy(
    title: str, location: str, description: str, expected: RemotePolicy
) -> None:
    assert detect_remote_policy(title, location, description) is expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("London", "London"),
        ("London (hybrid)", "London"),
        ("Hybrid - London", "London"),
        ("Manchester, Greater Manchester", "Manchester"),
        ("City of London, London", "City of London"),
        ("Leeds, West Yorkshire, UK", "Leeds"),
        ("Shoreditch, EC2A 4BX", "EC2A 4BX"),
        ("ec2a4bx", "EC2A 4BX"),
        ("M1", "M1"),
        ("Remote UK only", None),
        ("United Kingdom", None),
        ("Home Based", None),
        ("", None),
        (None, None),
    ],
)
def test_clean_location(raw: str | None, expected: str | None) -> None:
    assert clean_location(raw) == expected


@pytest.mark.parametrize(
    ("place", "expected"),
    [
        ("North West London", "London"),
        ("Central London", "London"),
        ("Greater Manchester", "Manchester"),
        ("South West England", None),
        ("London", None),
    ],
)
def test_broaden_location(place: str, expected: str | None) -> None:
    assert broaden_location(place) == expected


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Acme Fintech Ltd", "acme fintech"),
        ("Acme Fintech Limited", "acme fintech"),
        ("ACME FINTECH (UK) LTD.", "acme fintech"),
        ("Marks & Spencer Group plc", "marks and spencer"),
    ],
)
def test_company_key(name: str, expected: str) -> None:
    assert company_key(name) == expected


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Senior Python Developer (Hybrid)", "senior python developer"),
        ("Contract React Developer - Outside IR35", "contract react developer"),
        ("C# / .NET Engineer", "c# net engineer"),
        ("C++ Developer [Remote]", "c++ developer"),
    ],
)
def test_title_key(title: str, expected: str) -> None:
    assert title_key(title) == expected


def test_dedupe_hash_ignores_cosmetic_differences() -> None:
    a = dedupe_hash("Senior Python Developer", "Acme Fintech Ltd", "London")
    b = dedupe_hash("Senior Python Developer (Hybrid)", "ACME FINTECH", "london")
    c = dedupe_hash("Senior Python Developer", "Acme Fintech Ltd", "Manchester")
    assert a == b
    assert a != c


def test_slash_year_is_annual() -> None:
    parsed = parse_salary_text("£70K-£80K / year")
    assert parsed is not None
    assert (parsed.min, parsed.max, parsed.period) == (70_000, 80_000, SalaryPeriod.annual)
