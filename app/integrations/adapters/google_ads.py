"""Google Ads offline lead conversions through the Data Manager API.

Google Ads no longer accepts new offline conversion or enhanced-conversions-for-leads
integrations through ConversionUploadService.UploadClickConversions; since 2026-06-15
those must ingest events through the Data Manager API (datamanager.googleapis.com).
The access token therefore needs the https://www.googleapis.com/auth/datamanager scope.
"""

import re

from .base import Adapter, AdapterResult, IntegrationError

_ACCOUNT = re.compile(r"^[0-9]{10}$")
_ACTION = re.compile(r"^[0-9]{1,20}$")
_HASH = re.compile(r"^[A-Fa-f0-9]{64}$")
_TIMESTAMP = re.compile(
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,9})?(?:Z|[+-][0-9]{2}:[0-9]{2})$"
)
_CURRENCY = re.compile(r"^[A-Z]{3}$")
_CLICK_IDENTIFIERS = ("gclid", "gbraid", "wbraid")
_USER_IDENTIFIERS = ("hashed_email", "hashed_phone")
_EVENT_SOURCES = ("WEB", "APP", "IN_STORE", "PHONE", "MESSAGE", "OTHER")


class GoogleAdsAdapter(Adapter):
    key = "google_ads"
    department = "lead_research"
    auth = ("GOOGLE_ADS_ACCESS_TOKEN",)
    base_url = "https://datamanager.googleapis.com"

    def tools(self) -> list[dict]:
        return [{
            "name": "google_ads_ingest_lead_conversion",
            "description": (
                "Send one lead conversion to a Google Ads conversion action through the Data Manager API. "
                "Needs a click identifier or a hashed user identifier; the conversion action must accept "
                "uploaded clicks. Use validate_only to dry-run the request."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "operating_account_id": {"type": "string", "pattern": "^[0-9]{10}$"},
                    "login_account_id": {"type": "string", "pattern": "^[0-9]{10}$"},
                    "conversion_action_id": {"type": "string", "pattern": "^[0-9]{1,20}$"},
                    "event_timestamp": {"type": "string"},
                    "transaction_id": {"type": "string", "maxLength": 200},
                    "gclid": {"type": "string", "minLength": 1},
                    "gbraid": {"type": "string", "minLength": 1},
                    "wbraid": {"type": "string", "minLength": 1},
                    "hashed_email": {"type": "string", "pattern": "^[A-Fa-f0-9]{64}$"},
                    "hashed_phone": {"type": "string", "pattern": "^[A-Fa-f0-9]{64}$"},
                    "conversion_value": {"type": "number", "minimum": 0},
                    "currency": {"type": "string", "pattern": "^[A-Z]{3}$"},
                    "event_source": {"type": "string", "enum": list(_EVENT_SOURCES)},
                    "validate_only": {"type": "boolean", "default": False},
                },
                "required": ["operating_account_id", "conversion_action_id", "event_timestamp"],
                "anyOf": [
                    {"required": ["gclid"]}, {"required": ["gbraid"]}, {"required": ["wbraid"]},
                    {"required": ["hashed_email"]}, {"required": ["hashed_phone"]},
                ],
                "additionalProperties": False,
            },
        }]

    def _identifier(self, params: dict, name: str, pattern: re.Pattern | None = None) -> str:
        value = params[name]
        if not isinstance(value, str) or not value or value != value.strip():
            raise IntegrationError(f"{self.key}: invalid {name}")
        if pattern is not None and not pattern.fullmatch(value):
            raise IntegrationError(f"{self.key}: invalid {name}")
        if any(character.isspace() or not character.isprintable() for character in value):
            raise IntegrationError(f"{self.key}: invalid {name}")
        return value

    def _event(self, params: dict) -> dict:
        timestamp = params.get("event_timestamp")
        if not isinstance(timestamp, str) or not _TIMESTAMP.fullmatch(timestamp):
            raise IntegrationError(f"{self.key}: event_timestamp must be an RFC 3339 timestamp with an offset")
        identifiers = {name: self._identifier(params, name) for name in _CLICK_IDENTIFIERS if name in params}
        user_identifiers = [
            {name: self._identifier(params, name, _HASH)} for name in _USER_IDENTIFIERS if name in params
        ]
        if not identifiers and not user_identifiers:
            raise IntegrationError(f"{self.key}: a click or hashed user identifier is required")
        event_source = params.get("event_source", "WEB")
        if event_source not in _EVENT_SOURCES:
            raise IntegrationError(f"{self.key}: invalid event_source")
        event: dict = {"eventTimestamp": timestamp, "eventSource": event_source}
        if identifiers:
            event["adIdentifiers"] = identifiers
        if user_identifiers:
            event["userData"] = {"userIdentifiers": user_identifiers}
        if "transaction_id" in params:
            transaction_id = params["transaction_id"]
            if not isinstance(transaction_id, str) or not transaction_id.strip() or len(transaction_id) > 200:
                raise IntegrationError(f"{self.key}: invalid transaction_id")
            event["transactionId"] = transaction_id
        if "conversion_value" in params:
            value = params["conversion_value"]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
                raise IntegrationError(f"{self.key}: invalid conversion_value")
            currency = params.get("currency")
            if not isinstance(currency, str) or not _CURRENCY.fullmatch(currency):
                raise IntegrationError(f"{self.key}: conversion_value needs an ISO 4217 currency")
            event["conversionValue"] = float(value)
            event["currency"] = currency
        elif "currency" in params:
            raise IntegrationError(f"{self.key}: currency needs a conversion_value")
        return event

    def _execute(self, action: str, params: dict) -> AdapterResult:
        operating = params.get("operating_account_id")
        action_id = params.get("conversion_action_id")
        login = params.get("login_account_id", operating)
        if not isinstance(operating, str) or not _ACCOUNT.fullmatch(operating):
            raise IntegrationError(f"{self.key}: invalid operating_account_id")
        if not isinstance(login, str) or not _ACCOUNT.fullmatch(login):
            raise IntegrationError(f"{self.key}: invalid login_account_id")
        if not isinstance(action_id, str) or not _ACTION.fullmatch(action_id):
            raise IntegrationError(f"{self.key}: invalid conversion_action_id")
        validate_only = params.get("validate_only", False)
        if type(validate_only) is not bool:
            raise IntegrationError(f"{self.key}: invalid validate_only")
        body = {
            "destinations": [{
                "operatingAccount": {"accountType": "GOOGLE_ADS", "accountId": operating},
                "loginAccount": {"accountType": "GOOGLE_ADS", "accountId": login},
                "productDestinationId": action_id,
            }],
            "encoding": "HEX",
            "events": [self._event(params)],
            "validateOnly": validate_only,
        }
        response = self.call(
            "POST", "/v1/events:ingest",
            headers={"Authorization": f"Bearer {self.secret(self.auth[0])}"}, json=body,
        )
        raw = self.json(response)
        reference = raw.get("requestId")
        if raw.get("error") or not isinstance(reference, str) or not reference.strip():
            raise IntegrationError(f"{self.key}: provider did not confirm the conversion request")
        return self.result(action, reference, raw)


ADAPTER = GoogleAdsAdapter()
