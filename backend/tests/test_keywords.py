import pytest

from jobfinder.enrichment.keywords import (
    canonical_tech,
    detect_ir35,
    detect_seniority,
    detect_tech,
    tech_spans,
    unknown_tech,
)
from jobfinder.models import IR35Status, Seniority


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Python, FastAPI and PostgreSQL on AWS", ["Python", "FastAPI", "PostgreSQL", "AWS"]),
        ("JavaScript and TypeScript", ["JavaScript", "TypeScript"]),
        ("Java 21, Spring Boot", ["Java", "Spring"]),
        ("C# / .NET 10, ASP.NET Core", ["C#", ".NET"]),
        ("Modern C++ (C++20)", ["C++"]),
        ("React, Next.js and Node.js", ["React", "Next.js", "Node.js"]),
        ("Kubernetes (k8s), Terraform, Docker", ["Docker", "Kubernetes", "Terraform"]),
        ("Backend in Go, gRPC", ["Go"]),
        ("Golang microservices", ["Go"]),
        ("Go developer needed", ["Go"]),
        ("SQL Server and T-SQL", ["SQL", "SQL Server"]),
        # False positives this dictionary must avoid:
        ("We react quickly to incidents", []),
        ("Go further with a great team; ready to go live", []),
        ("PostgreSQL only", ["PostgreSQL"]),  # not SQL
        ("JavaScript only", ["JavaScript"]),  # not Java
        ("Strong spring onboarding programme", []),
        ("", []),
    ],
)
def test_detect_tech(text: str, expected: list[str]) -> None:
    assert detect_tech(text) == expected


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("python", "Python"),
        ("  Python ", "Python"),
        ("golang", "Go"),
        ("k8s", "Kubernetes"),
        ("postgres", "PostgreSQL"),
        ("C#", "C#"),
        ("dotnet", ".NET"),
        ("cobol", None),
    ],
)
def test_canonical_tech(name: str, expected: str | None) -> None:
    assert canonical_tech(name) == expected


def test_unknown_tech() -> None:
    assert unknown_tech(["Python", "COBOL", "k8s"]) == ["COBOL"]


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Senior Python Developer", Seniority.senior),
        ("Snr. Software Engineer", Seniority.senior),
        ("Lead Backend Engineer", Seniority.lead),
        ("Senior/Lead Developer", Seniority.lead),
        ("Engineering Manager", Seniority.lead),
        ("Principal Engineer", Seniority.principal),
        ("Staff Software Engineer", Seniority.principal),
        ("Head of Engineering", Seniority.head),
        ("Mid-level Developer", Seniority.mid),
        ("Mid-Senior Developer", Seniority.senior),
        ("Graduate Software Developer", Seniority.junior),
        ("Trainee Software Developer", Seniority.junior),
        ("Junior Frontend Developer", Seniority.junior),
        ("Software Engineering Intern", Seniority.intern),
        ("Software Engineer", None),
        ("Python Developer", None),
    ],
)
def test_detect_seniority(title: str, expected: Seniority | None) -> None:
    assert detect_seniority(title) is expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("6 month contract, outside IR35", IR35Status.outside),
        ("Contract - Outside of IR35", IR35Status.outside),
        ("Inside IR35 via umbrella", IR35Status.inside),
        ("Inside or outside IR35 TBC", IR35Status.unknown),
        ("Permanent role", IR35Status.unknown),
    ],
)
def test_detect_ir35(text: str, expected: IR35Status) -> None:
    assert detect_ir35(text) is expected


def test_tech_spans_prefers_longest_and_sorts() -> None:
    text = "React Native and React, plus Python."
    assert tech_spans(text) == [
        ("React Native", 0, 12),
        ("React", 17, 22),
        ("Python", 29, 35),
    ]
    assert [text[start:end] for _, start, end in tech_spans(text)] == [
        "React Native",
        "React",
        "Python",
    ]
