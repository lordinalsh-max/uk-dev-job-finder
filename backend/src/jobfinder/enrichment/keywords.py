"""Keyword/regex extraction: tech stack, seniority, IR35. Phase 6's LLM extractor builds on it.

To teach it a new technology, add a line to `_TECH`. Rescoring re-runs extraction on every
stored job, so changes apply retroactively.
"""

import re
from collections.abc import Iterable

from jobfinder.models.enums import IR35Status, Seniority


def _term(*aliases: str) -> str:
    """Case-insensitive aliases, delimited so 'Java' doesn't match 'JavaScript' and
    'SQL' doesn't match 'PostgreSQL'. `#`, `+` and `.` count as part of a term."""
    joined = "|".join(re.escape(alias) for alias in aliases)
    return rf"(?i:(?<![\w#+.])(?:{joined})(?![\w#+]))"


def _cased(*aliases: str) -> str:
    """Case-sensitive, for words that are also ordinary English ('React', 'Spark')."""
    joined = "|".join(re.escape(alias) for alias in aliases)
    return rf"(?<![\w#+.])(?:{joined})(?![\w#+])"


# "Go" is ordinary English, so it only counts next to list punctuation or a tech noun.
_GO = (
    r"(?i:\bgolang\b)"
    r"|(?<![\w#+.])Go(?=\s*[,/)]|\s+(?:developer|engineer|programming|microservices|services)\b)"
    r"|(?<=[,/(]\s)Go\b|(?<=[,/(])Go\b"
)

_TECH: dict[str, str] = {
    "Python": _term("python"),
    "Java": _term("java"),
    "JavaScript": _term("javascript", "js", "ecmascript"),
    "TypeScript": _term("typescript", "ts"),
    "Go": _GO,
    "Rust": _term("rust", "rustlang"),
    "C#": _term("c#", "csharp", "c sharp"),
    ".NET": _term(".net", "asp.net", "dotnet", ".net core"),
    "C++": _term("c++", "cpp"),
    "Ruby": _term("ruby"),
    "Rails": _term("rails", "ruby on rails", "ror"),
    "PHP": _term("php"),
    "Laravel": _term("laravel"),
    "Kotlin": _term("kotlin"),
    "Swift": _cased("Swift", "SwiftUI"),
    "Scala": _term("scala"),
    "Elixir": _term("elixir"),
    "Haskell": _term("haskell"),
    "Clojure": _term("clojure"),
    "Dart": _cased("Dart"),
    "Flutter": _term("flutter"),
    "React": _cased("React", "ReactJS", "React.js", "react.js", "reactjs"),
    "React Native": _term("react native"),
    "Angular": _term("angular", "angularjs"),
    "Vue": _term("vue", "vue.js", "vuejs", "nuxt"),
    "Svelte": _term("svelte", "sveltekit"),
    "Next.js": _term("next.js", "nextjs"),
    "Node.js": _term("node.js", "nodejs", "node js"),
    "Django": _term("django"),
    "Flask": _term("flask"),
    "FastAPI": _term("fastapi"),
    "Spring": _term("spring boot", "spring framework", "spring cloud", "springboot"),
    "SQL": _term("sql", "t-sql", "tsql"),
    "PostgreSQL": _term("postgresql", "postgres"),
    "MySQL": _term("mysql", "mariadb"),
    "SQL Server": _term("sql server", "mssql"),
    "MongoDB": _term("mongodb", "mongo"),
    "Redis": _term("redis"),
    "Elasticsearch": _term("elasticsearch", "opensearch"),
    "Kafka": _term("kafka"),
    "RabbitMQ": _term("rabbitmq"),
    "GraphQL": _term("graphql"),
    "AWS": _term("aws", "amazon web services", "lambda", "ec2", "s3"),
    "Azure": _term("azure"),
    "GCP": _term("gcp", "google cloud", "bigquery"),
    "Docker": _term("docker", "dockerfile"),
    "Kubernetes": _term("kubernetes", "k8s", "eks", "aks", "gke"),
    "Terraform": _term("terraform"),
    "Ansible": _term("ansible"),
    "Linux": _term("linux", "unix"),
    "Spark": _cased("Spark", "PySpark", "pyspark"),
    "Airflow": _term("airflow"),
    "dbt": _cased("dbt", "DBT"),
    "Snowflake": _cased("Snowflake"),
    "Pandas": _term("pandas"),
    "PyTorch": _term("pytorch"),
    "TensorFlow": _term("tensorflow"),
    "Tailwind": _term("tailwind", "tailwindcss"),
    "HTML/CSS": _term("html", "css", "html5", "css3", "sass", "scss"),
}
_TECH_PATTERNS = {name: re.compile(pattern) for name, pattern in _TECH.items()}

# Lower-cased canonical names and simple aliases, for normalising user preferences.
_TECH_ALIASES: dict[str, str] = {name.lower(): name for name in _TECH} | {
    "golang": "Go",
    "js": "JavaScript",
    "ts": "TypeScript",
    "csharp": "C#",
    "dotnet": ".NET",
    "net": ".NET",
    "postgres": "PostgreSQL",
    "node": "Node.js",
    "nodejs": "Node.js",
    "react.js": "React",
    "reactjs": "React",
    "vue.js": "Vue",
    "nextjs": "Next.js",
    "k8s": "Kubernetes",
    "ror": "Rails",
    "ruby on rails": "Rails",
    "spring boot": "Spring",
    "html": "HTML/CSS",
    "css": "HTML/CSS",
    "mongo": "MongoDB",
    "gcloud": "GCP",
}


def detect_tech(text: str) -> list[str]:
    """Canonical tech names mentioned in `text`, in dictionary order."""
    return [name for name, pattern in _TECH_PATTERNS.items() if pattern.search(text)]


def tech_spans(text: str) -> list[tuple[str, int, int]]:
    """(canonical name, start, end) for each tech mention, sorted, without overlaps.

    Where mentions overlap ('React Native' contains 'React'), the longest wins.
    """
    found = [
        (name, match.start(), match.end())
        for name, pattern in _TECH_PATTERNS.items()
        for match in pattern.finditer(text)
    ]
    found.sort(key=lambda span: (span[1], -(span[2] - span[1])))
    spans: list[tuple[str, int, int]] = []
    for span in found:
        if not spans or span[1] >= spans[-1][2]:
            spans.append(span)
    return spans


def canonical_tech(name: str) -> str | None:
    return _TECH_ALIASES.get(" ".join(name.lower().split()))


def unknown_tech(names: Iterable[str]) -> list[str]:
    return [name for name in names if canonical_tech(name) is None]


_SENIORITY_PATTERNS = [
    (Seniority.head, r"\bhead\s+of\b|\bdirector\b|\bvp\b|\bvice\s+president\b|\bcto\b|\bchief\b"),
    (
        Seniority.principal,
        r"\bprincipal\b|\bdistinguished\b|\bstaff\s+(?:\w+\s+)?(?:engineer|developer)\b",
    ),
    (Seniority.lead, r"\blead\b|\bengineering\s+manager\b|\bteam\s+leader?\b"),
    (Seniority.senior, r"\bsenior\b|\bsnr\b|\bsr\b"),
    (Seniority.mid, r"\bmid(?:[\s-]?(?:level|weight|senior))?\b|\bintermediate\b"),
    (
        Seniority.junior,
        r"\bjunior\b|\bjnr\b|\bgraduate\b|\bgrad\b|\btrainee\b|\bentry[\s-]level\b|\bapprentice",
    ),
    (Seniority.intern, r"\binterns?(?:hip)?\b|\bplacement\s+(?:year|student)\b"),
]
_SENIORITY_REGEXES = [(level, re.compile(p, re.I)) for level, p in _SENIORITY_PATTERNS]


def detect_seniority(title: str) -> Seniority | None:
    """Most senior level named in the title ('Senior/Lead Engineer' -> lead). None if unstated."""
    found = [level for level, pattern in _SENIORITY_REGEXES if pattern.search(title)]
    return max(found, key=lambda level: level.rank) if found else None


_OUTSIDE_IR35 = re.compile(r"\boutside\s+(?:of\s+)?(?:the\s+)?ir35\b", re.I)
_INSIDE_IR35 = re.compile(r"\binside\s+(?:of\s+)?(?:the\s+)?ir35\b", re.I)
_EITHER_IR35 = re.compile(r"\b(?:inside|outside)\s*(?:or|/)\s*(?:inside|outside)\b", re.I)


def detect_ir35(text: str) -> IR35Status:
    if _EITHER_IR35.search(text):  # "inside or outside IR35 TBC"
        return IR35Status.unknown
    outside = bool(_OUTSIDE_IR35.search(text))
    inside = bool(_INSIDE_IR35.search(text))
    if outside == inside:
        return IR35Status.unknown
    return IR35Status.outside if outside else IR35Status.inside


def known_tech() -> list[str]:
    """Every canonical tech name, for autocompletion."""
    return sorted(_TECH, key=str.lower)
