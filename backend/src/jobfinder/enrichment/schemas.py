"""Structured LLM output schemas. Kept free of SDK imports so scoring and the API can use them.

Every field is required (no defaults), so the generated JSON schema lists them all under
`required`, as structured outputs expects. "unknown" or null means the advert doesn't say.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class JobExtraction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tech_stack: list[str] = Field(description="Specific technologies the role uses or requires")
    seniority: Literal["intern", "junior", "mid", "senior", "lead", "principal", "head", "unknown"]
    ir35: Literal["inside", "outside", "unknown"]
    visa_sponsorship: Literal["offered", "not_offered", "unknown"]
    years_experience_min: int | None
    remote_policy: Literal["remote", "hybrid", "onsite", "unknown"]
    office_days_per_week: int | None
    key_requirements: list[str] = Field(description="Up to 8 concrete must-haves, short")
    summary: str = Field(description="One sentence on what the role actually does")


class CompanySummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: str = Field(description="Two or three plain sentences on what the company does")
    industry: str = Field(description="A short industry label, e.g. 'Fintech', 'Retail'")
    is_recruitment_agency: bool
