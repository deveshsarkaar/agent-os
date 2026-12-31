"""Facebook lead-ad intake: leadgen webhook verification, parsing and lead retrieval."""

import hmac
import re

from .base import Adapter, AdapterResult, IntegrationError

_LEAD_ID = re.compile(r"^[0-9]{1,32}$")
_OBJECT_ID = re.compile(r"^[0-9]{1,32}$")
_LEAD_FIELDS = "id,created_time,field_data,form_id,ad_id,adset_id,campaign_id,is_organic,platform"


def _object_id(value: object) -> str | None:
    return value if isinstance(value, str) and _OBJECT_ID.fullmatch(value) else None


class MetaLeadAdsAdapter(Adapter):
    key = "meta_lead_ads"
    department = "lead_research"
    auth = ("META_LEAD_ACCESS_TOKEN",)
    base_url = "https://graph.facebook.com"

    def tools(self) -> list[dict]:
        return [
            {
                "name": "meta_lead_ads_verify_webhook",
                "description": (
                    "Check a leadgen webhook subscription handshake and return the challenge to echo. "
                    "Compares the request's verify token with META_LEAD_VERIFY_TOKEN; sends no request."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "mode": {"type": "string"},
                        "verify_token": {"type": "string"},
                        "challenge": {"type": "string"},
                    },
                    "required": ["mode", "verify_token", "challenge"],
                    "additionalProperties": False,
                },
            },
            {
                "name": "meta_lead_ads_parse_webhook",
                "description": (
                    "Normalize a leadgen webhook payload into leads with a stable dedupe key. "
                    "Parses locally and sends no request."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {"payload": {"type": "object"}},
                    "required": ["payload"],
                    "additionalProperties": False,
                },
            },
            {
                "name": "meta_lead_ads_get_lead",
                "description": "Read one lead's submitted field data from Facebook by its leadgen ID.",
                "input_schema": {
                    "type": "object",
                    "properties": {"lead_id": {"type": "string", "pattern": "^[0-9]{1,32}$"}},
                    "required": ["lead_id"],
                    "additionalProperties": False,
                },
            },
        ]

    def _leads(self, payload: object) -> list[dict]:
        if not isinstance(payload, dict) or payload.get("object") != "page" or not isinstance(payload.get("entry"), list):
            raise IntegrationError(f"{self.key}: invalid webhook payload")
        leads: list[dict] = []
        seen: set[str] = set()
        for entry in payload["entry"]:
            if not isinstance(entry, dict) or not isinstance(entry.get("changes"), list):
                raise IntegrationError(f"{self.key}: invalid webhook payload")
            for change in entry["changes"]:
                if not isinstance(change, dict):
                    raise IntegrationError(f"{self.key}: invalid webhook payload")
                if change.get("field") != "leadgen":
                    continue
                value = change.get("value")
                if not isinstance(value, dict):
                    raise IntegrationError(f"{self.key}: invalid webhook payload")
                leadgen_id = _object_id(value.get("leadgen_id"))
                if leadgen_id is None:
                    raise IntegrationError(f"{self.key}: invalid leadgen ID")
                dedupe_key = f"meta_lead:{leadgen_id}"
                if dedupe_key in seen:
                    continue
                seen.add(dedupe_key)
                lead = {
                    "lead_id": leadgen_id,
                    "dedupe_key": dedupe_key,
                    "page_id": _object_id(value.get("page_id")),
                    "form_id": _object_id(value.get("form_id")),
                    "ad_id": _object_id(value.get("ad_id")),
                    "adgroup_id": _object_id(value.get("adgroup_id")),
                    "created_time": value.get("created_time"),
                }
                leads.append(lead)
        return leads

    def _normalize_lead(self, raw: dict) -> dict:
        field_data = raw.get("field_data")
        if field_data is not None and not isinstance(field_data, list):
            raise IntegrationError(f"{self.key}: invalid lead response")
        fields: dict[str, object] = {}
        for item in field_data or []:
            if not isinstance(item, dict) or not isinstance(item.get("name"), str):
                raise IntegrationError(f"{self.key}: invalid lead response")
            values = item.get("values")
            if not isinstance(values, list) or not all(isinstance(entry, str) for entry in values):
                raise IntegrationError(f"{self.key}: invalid lead response")
            fields[item["name"]] = values[0] if len(values) == 1 else values
        lead_id = raw.get("id")
        return {
            "lead_id": lead_id,
            "dedupe_key": f"meta_lead:{lead_id}",
            "created_time": raw.get("created_time"),
            "form_id": raw.get("form_id"),
            "ad_id": raw.get("ad_id"),
            "adset_id": raw.get("adset_id"),
            "campaign_id": raw.get("campaign_id"),
            "platform": raw.get("platform"),
            "is_organic": raw.get("is_organic"),
            "fields": fields,
        }

    def _execute(self, action: str, params: dict) -> AdapterResult:
        if action == "meta_lead_ads_verify_webhook":
            mode = params.get("mode")
            token = params.get("verify_token")
            challenge = params.get("challenge")
            expected = self.secret("META_LEAD_VERIFY_TOKEN")
            if mode != "subscribe":
                raise IntegrationError(f"{self.key}: unsupported webhook mode")
            if (
                not isinstance(token, str) or not token
                or not isinstance(challenge, str) or not re.fullmatch(r"[0-9]{1,64}", challenge)
            ):
                raise IntegrationError(f"{self.key}: invalid webhook verification request")
            if not hmac.compare_digest(token.encode(), expected.encode()):
                raise IntegrationError(f"{self.key}: webhook verification token mismatch")
            return self.result(action, challenge, {"challenge": challenge})

        if action == "meta_lead_ads_parse_webhook":
            leads = self._leads(params.get("payload"))
            return self.result(action, "", {"count": len(leads), "leads": leads})

        lead_id = params.get("lead_id")
        if not isinstance(lead_id, str) or not _LEAD_ID.fullmatch(lead_id):
            raise IntegrationError(f"{self.key}: invalid lead_id")
        response = self.call(
            "GET", f"/v26.0/{lead_id}",
            headers={"Authorization": f"Bearer {self.secret(self.auth[0])}"}, params={"fields": _LEAD_FIELDS},
        )
        raw = self.json(response)
        if raw.get("error") or raw.get("id") != lead_id:
            raise IntegrationError(f"{self.key}: provider did not confirm this lead")
        return self.result(action, lead_id, self._normalize_lead(raw))


ADAPTER = MetaLeadAdsAdapter()
