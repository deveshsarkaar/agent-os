"""Onboarding model: the only required answer is the organization name.

Industry picks the pack. Everything else is optional, so a new tenant can start in under a
minute. Business specifics (property type, budget, treatment) are learned from real
conversations by the agents, never asked in a setup form.
"""
from typing import Optional

from pydantic import BaseModel, Field, field_validator

from .packs import PackError, list_packs


class OnboardingRequest(BaseModel):
    industry: str = Field(..., description="pack key, for example real_estate")
    organization_name: str = Field(..., min_length=2, max_length=120)
    brand_name: Optional[str] = Field(default=None, max_length=120)
    logo_url: Optional[str] = Field(default=None, max_length=500)
    gst_number: Optional[str] = Field(default=None, max_length=20)
    whatsapp_number: Optional[str] = Field(default=None, max_length=20)

    @field_validator("industry")
    @classmethod
    def known_industry(cls, value: str) -> str:
        if value not in list_packs():
            raise ValueError("unknown industry pack: %s" % value)
        return value

    @field_validator("organization_name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("organization_name is required")
        return cleaned

    @field_validator("gst_number")
    @classmethod
    def gst_shape(cls, value: Optional[str]) -> Optional[str]:
        if value is None or value == "":
            return None
        compact = value.replace(" ", "").upper()
        if len(compact) != 15:
            raise ValueError("GST number must be 15 characters")
        return compact

    def display_name(self) -> str:
        return self.brand_name or self.organization_name


class OnboardingResult(BaseModel):
    tenant_slug: str
    display_name: str
    industry: str
    departments: int
    agents: int


def preview(request: OnboardingRequest) -> OnboardingResult:
    from .packs import load_pack

    try:
        pack = load_pack(request.industry)
    except PackError as error:  # pragma: no cover - guarded by the validator
        raise ValueError(str(error)) from error
    departments = pack["departments"]
    agents = sum(len(d["agents"]) for d in departments)
    slug = "-".join(request.organization_name.lower().split())[:60]
    return OnboardingResult(tenant_slug=slug, display_name=request.display_name(),
                            industry=pack["key"], departments=len(departments), agents=agents)
