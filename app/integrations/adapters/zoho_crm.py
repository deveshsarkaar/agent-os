"""Zoho CRM v8 lead insert with a pre-issued access token."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, EmailStr, Field, ValidationError

from .base import Adapter, AdapterResult, IntegrationError


_API_DOMAINS = frozenset(
    f"https://{env}.zohoapis.{region}"
    for env in ("www", "sandbox", "developer")
    for region in ("com", "com.au", "eu", "in", "com.cn", "jp", "ca", "sa")
)


class _Lead(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    last_name: Annotated[
        str, Field(min_length=1, max_length=255, serialization_alias="Last_Name")
    ]
    first_name: str | None = Field(default=None, serialization_alias="First_Name")
    company: str | None = Field(default=None, serialization_alias="Company")
    email: EmailStr | None = Field(default=None, serialization_alias="Email")
    phone: str | None = Field(default=None, serialization_alias="Phone")


class ZohoCRMAdapter(Adapter):
    key = "zoho_crm"
    department = "sales"
    auth = ("ZOHO_CRM_ACCESS_TOKEN", "ZOHO_CRM_API_DOMAIN")
    base_url = "https://www.zohoapis.com"

    def tools(self) -> list[dict]:
        return [
            {
                "name": "zoho_crm_create_lead",
                "description": "Create a lead in Zoho CRM with last name and optional contact information.",
                "input_schema": _Lead.model_json_schema(),
            }
        ]

    def _execute(self, action: str, params: dict) -> AdapterResult:
        try:
            lead = _Lead.model_validate(params)
        except ValidationError:
            raise IntegrationError(f"{self.key}: invalid lead input") from None

        # The token response provides api_domain. Do not expose it as tool input.
        domain = self.secret("ZOHO_CRM_API_DOMAIN").strip().lower().rstrip("/")
        if domain not in _API_DOMAINS:
            raise IntegrationError(f"{self.key}: unsupported API domain")
        raw = self.json(
            self.call(
                "POST",
                "/crm/v8/Leads",
                base_url=domain,
                headers={
                    "Authorization": f"Zoho-oauthtoken {self.secret('ZOHO_CRM_ACCESS_TOKEN')}"
                },
                json={
                    "data": [lead.model_dump(by_alias=True, exclude_none=True)],
                    "trigger": [],
                    "skip_feature_execution": [{"name": "cadences"}],
                },
            )
        )
        items = raw.get("data")
        if isinstance(items, list) and len(items) == 1 and isinstance(items[0], dict):
            item = items[0]
            details = item.get("details")
            if (
                item.get("code") == "SUCCESS"
                and item.get("status") == "success"
                and isinstance(details, dict)
            ):
                record_id = details.get("id")
                if (
                    isinstance(record_id, str)
                    and record_id.isascii()
                    and record_id.isdigit()
                ):
                    return self.result(action, record_id, raw)
        raise IntegrationError(f"{self.key}: response did not confirm a new lead")


ADAPTER = ZohoCRMAdapter()
