"""Pure normalisation helpers: text, salary, remote policy, location strings and dedupe keys."""

import hashlib
import re
from dataclasses import dataclass
from html.parser import HTMLParser

from jobfinder.models.enums import RemotePolicy, SalaryPeriod

# --- HTML -> text -----------------------------------------------------------------------

_BLOCK_TAGS = {"p", "div", "br", "ul", "ol", "tr", "h1", "h2", "h3", "h4", "h5", "h6"}


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "li":
            self.parts.append("\n• ")
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in _BLOCK_TAGS or tag == "li":
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def html_to_text(html: str) -> str:
    """Strip tags and decode entities, keeping paragraph and list structure as newlines."""
    parser = _TextExtractor()
    parser.feed(html)
    parser.close()
    lines = [" ".join(line.split()) for line in "".join(parser.parts).splitlines()]
    text = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


# --- Salary -----------------------------------------------------------------------------

WORKING_DAYS_PER_YEAR = 220
HOURS_PER_DAY = 7.5
_ANNUAL_MULTIPLIER = {
    SalaryPeriod.annual: 1.0,
    SalaryPeriod.daily: WORKING_DAYS_PER_YEAR,
    SalaryPeriod.hourly: WORKING_DAYS_PER_YEAR * HOURS_PER_DAY,
}


@dataclass(frozen=True)
class Salary:
    min: float | None
    max: float | None
    period: SalaryPeriod
    annual_min: float | None
    annual_max: float | None


_NO_SALARY = Salary(None, None, SalaryPeriod.unknown, None, None)

_DASHES = "-" + chr(0x2013) + chr(0x2014)  # hyphen, en dash, em dash
_AMOUNT = r"(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s?([kK])?"
_SALARY_TEXT = re.compile(
    rf"£\s?{_AMOUNT}(?:\s?(?:[{_DASHES}]|to)\s?£?\s?{_AMOUNT})?(?P<tail>[^£\n]{{0,30}})"
)
_PERIOD_WORDS = [
    (re.compile(r"per\s+day|/\s?day|\bp/?d\b|a\s+day|daily|day\s+rate", re.I), SalaryPeriod.daily),
    (re.compile(r"per\s+hour|/\s?h(?:ou)?r|\bp/?h\b|an\s+hour|hourly", re.I), SalaryPeriod.hourly),
    (
        re.compile(r"per\s+annum|\bp\.?a\.?\b|a\s+year|per\s+year|/\s?(?:yr|year)\b|annual", re.I),
        SalaryPeriod.annual,
    ),
]


def _amount(number: str, k: str | None) -> float:
    value = float(number.replace(",", ""))
    return value * 1000 if k else value


def parse_salary_text(text: str) -> Salary | None:
    """Find the first £ figure or range in free text, e.g. '£500 - £600 per day', '£55-65k'."""
    for match in _SALARY_TEXT.finditer(text):
        low = _amount(match[1], match[2])
        high = _amount(match[3], match[4]) if match[3] else None
        if high is not None and match[4] and not match[2] and low < 1000:
            low *= 1000  # "£55-65k": the k applies to both ends
        if max(low, high or 0) < 7:  # "£1 million funding", "£5 voucher": not a wage
            continue
        period = next(
            (p for pattern, p in _PERIOD_WORDS if pattern.search(match["tail"])),
            SalaryPeriod.unknown,
        )
        if high is not None:
            return Salary(low, high, period, None, None)
        if "up to" in text[max(0, match.start() - 8) : match.start()].lower():
            return Salary(None, low, period, None, None)
        return Salary(low, low, period, None, None)
    return None


def infer_salary_period(amount: float) -> SalaryPeriod:
    """UK dev pay by magnitude: under £200 is hourly, under £2,000 a day rate, else annual."""
    if amount < 200:
        return SalaryPeriod.hourly
    if amount < 2000:
        return SalaryPeriod.daily
    return SalaryPeriod.annual


def annualise(amount: float | None, period: SalaryPeriod) -> float | None:
    if amount is None or period is SalaryPeriod.unknown:
        return None
    return round(amount * _ANNUAL_MULTIPLIER[period], 2)


def resolve_salary(
    salary_min: float | None, salary_max: float | None, period: SalaryPeriod, text: str
) -> Salary:
    """Fill a missing salary or period from the text, then compute annual equivalents."""
    # Reed sends minimumSalary=0 when no minimum is stated.
    salary_min = salary_min if salary_min is not None and salary_min > 0 else None
    salary_max = salary_max if salary_max is not None and salary_max > 0 else None
    parsed = parse_salary_text(text)
    if salary_min is None and salary_max is None:
        if parsed is None:
            return _NO_SALARY
        salary_min, salary_max = parsed.min, parsed.max
    if period is SalaryPeriod.unknown and parsed is not None:
        period = parsed.period
    if period is SalaryPeriod.unknown:
        reference = salary_max if salary_max is not None else salary_min
        assert reference is not None
        period = infer_salary_period(reference)
    return Salary(
        salary_min,
        salary_max,
        period,
        annualise(salary_min, period),
        annualise(salary_max, period),
    )


# --- Remote policy ----------------------------------------------------------------------

_OFFICE = r"(?:the\s+|our\s+|an?\s+)?(?:office|site)"
_HYBRID = re.compile(
    rf"\bhybrid\b|\b[1-4](?:\s*-\s*[1-4])?\s*days?\s+(?:a|per|each)\s+week\s+(?:in|at|on)\s+{_OFFICE}"
    rf"|\b[1-4](?:\s*-\s*[1-4])?\s*days?\s+(?:in|at|on)\s+{_OFFICE}",
    re.I,
)
_NOT_REMOTE = re.compile(
    r"\b(?:no|not|non)[\s-](?:an?\s+)?(?:fully\s+)?remote\b"
    r"|\bremote\s+(?:working\s+)?(?:is\s+)?not\s+(?:possible|available|offered)",
    re.I,
)
_REMOTE = re.compile(r"\bremote\b|\bwork(?:ing)?\s+from\s+home\b|\bwfh\b|\bhome[\s-]based\b", re.I)
_ONSITE = re.compile(
    rf"\bon[\s-]?site\b|\boffice[\s-]based\b|\b5\s+days\s+(?:a|per)\s+week\s+(?:in|at)\s+{_OFFICE}"
    r"|\bfully\s+office\b",
    re.I,
)


def _classify_remote(text: str) -> RemotePolicy:
    if _HYBRID.search(text):
        return RemotePolicy.hybrid
    if _NOT_REMOTE.search(text):
        return RemotePolicy.onsite
    if _REMOTE.search(text):
        return RemotePolicy.remote
    if _ONSITE.search(text):
        return RemotePolicy.onsite
    return RemotePolicy.unknown


def detect_remote_policy(title: str, location: str | None, description: str) -> RemotePolicy:
    """Title and location are explicit, so they win. The description is the fallback."""
    headline = _classify_remote(f"{title} {location or ''}")
    if headline is not RemotePolicy.unknown:
        return headline
    return _classify_remote(description)


# --- Location strings -------------------------------------------------------------------

POSTCODE = re.compile(r"\b([A-Z]{1,2}\d[A-Z\d]?)\s*(\d[A-Z]{2})\b", re.I)
OUTCODE = re.compile(r"[A-Z]{1,2}\d[A-Z\d]?", re.I)
_LOCATION_NOISE = re.compile(
    r"\([^)]*\)|\b(?:fully\s+)?remote\b|\bhybrid\b|\bhome[\s-]based\b|\bwork\s+from\s+home\b"
    r"|\bon[\s-]?site\b|\boffice\b|\bonly\b|\bbased\b|\bhq\b",
    re.I,
)
_COUNTRIES = {
    "uk",
    "u.k.",
    "united kingdom",
    "gb",
    "great britain",
    "england",
    "scotland",
    "wales",
    "northern ireland",
    "nationwide",
    "anywhere",
}


def clean_location(raw: str | None) -> str | None:
    """Reduce a location string to something geocodable: a postcode or the most specific place.

    'London (hybrid)' -> 'London'; 'Manchester, Greater Manchester' -> 'Manchester';
    'Remote UK only' -> None; 'Shoreditch, EC2A 4BX' -> 'EC2A 4BX'.
    """
    if not raw:
        return None
    postcode = POSTCODE.search(raw)
    if postcode:
        return f"{postcode[1]} {postcode[2]}".upper()
    text = _LOCATION_NOISE.sub(" ", raw)
    for part in re.split(r"[,|/;]", text):
        place = " ".join(part.strip(f" .{_DASHES}").split())
        if place and place.lower() not in _COUNTRIES:
            return place
    return None


_COMPASS = re.compile(
    r"^(?:(?:north|south|east|west|central|greater|inner|outer|mid)[\s-]+)+", re.I
)


def broaden_location(place: str) -> str | None:
    """'North West London' -> 'London', 'Greater Manchester' -> 'Manchester'. None if unchanged."""
    broader = clean_location(_COMPASS.sub("", place))
    return broader if broader and broader.casefold() != place.casefold() else None


# --- Dedupe keys ------------------------------------------------------------------------

_COMPANY_NOISE = re.compile(
    r"\b(?:ltd|limited|plc|llp|llc|inc|incorporated|group|holdings|uk|co|company|the)\b"
)
_TITLE_NOISE = re.compile(
    r"\b(?:inside|outside)\s+ir35\b|\bfully\s+remote\b|\bremote\b|\bhybrid\b", re.I
)


def company_key(name: str) -> str:
    text = name.lower().replace("&", " and ")
    text = re.sub(r"[^\w\s]", " ", text)
    return " ".join(_COMPANY_NOISE.sub(" ", text).split())


def title_key(title: str) -> str:
    text = _TITLE_NOISE.sub(" ", title.lower())
    text = re.sub(r"[^\w\s+#]", " ", text)  # keep c#, c++
    return " ".join(text.split())


def dedupe_hash(title: str, company: str, location: str | None) -> str:
    key = "|".join((title_key(title), company_key(company), (location or "").strip().lower()))
    return hashlib.sha1(key.encode()).hexdigest()[:16]
