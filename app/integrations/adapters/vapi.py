"""Vapi calls: place, read, list, tag and delete them, and read their events."""

import httpx

from ._call_events import CallEventMixin, vapi_call_event
from ._calling import (
    E164,
    accepted,
    count,
    json_array,
    optional_iso,
    optional_text,
    path_segment,
    phone,
    string_map,
    text,
    tool,
)
from .base import Adapter, AdapterResult, IntegrationError

_CREATE = "vapi_create_call"
_GET = "vapi_get_call"
_LIST = "vapi_list_calls"
_UPDATE = "vapi_update_call"
_DELETE = "vapi_delete_call"
_EVENT = "vapi_call_event"

_FILTERS = {
    "assistant_id": "assistantId",
    "phone_number_id": "phoneNumberId",
    "call_id": "id",
}
_WINDOWS = {
    "created_after": "createdAtGt",
    "created_before": "createdAtLt",
    "updated_after": "updatedAtGt",
    "updated_before": "updatedAtLt",
}


class VapiAdapter(CallEventMixin, Adapter):
    key = "vapi"
    department = "calling"
    auth = ("VAPI_API_KEY",)
    base_url = "https://api.vapi.ai"

    provider = "vapi"
    webhook_secret_env = "VAPI_WEBHOOK_SECRET"
    event_action = _EVENT
    display = "Vapi"

    def tools(self) -> list[dict]:
        call_id = {
            "type": "string",
            "minLength": 1,
            "maxLength": 128,
            "description": "Vapi call ID.",
        }
        return [
            tool(
                _CREATE,
                "Place a Vapi call using a saved Vapi assistant and Vapi "
                "phone-number ID.",
                {
                    "assistant_id": {
                        "type": "string",
                        "minLength": 1,
                        "description": "Saved assistant ID.",
                    },
                    "phone_number_id": {
                        "type": "string",
                        "minLength": 1,
                        "description": "Vapi phone-number ID.",
                    },
                    "to_number": phone("Customer's number in E.164."),
                    "name": {
                        "type": "string",
                        "minLength": 1,
                        "maxLength": 200,
                        "description": "Reference name Vapi keeps on the call, for "
                        "example the lead or contact it belongs to.",
                    },
                    "metadata": {
                        "type": "object",
                        "description": "Tags Vapi stores on the call and echoes "
                        "back in its events, such as lead_id or crm_deal_id.",
                    },
                },
                ("assistant_id", "phone_number_id", "to_number"),
            ),
            tool(
                _GET,
                "Read one Vapi call by ID: status, ended reason, duration and cost.",
                {"call_id": call_id},
                ("call_id",),
            ),
            tool(
                _LIST,
                "List this organization's Vapi calls, newest first, optionally "
                "filtered by assistant, phone number, call ID or a created/updated "
                "time window.",
                {
                    "assistant_id": {
                        "type": "string",
                        "minLength": 1,
                        "description": "Only calls placed by this assistant.",
                    },
                    "phone_number_id": {
                        "type": "string",
                        "minLength": 1,
                        "description": "Only calls on this Vapi phone number.",
                    },
                    "call_id": {
                        "type": "string",
                        "minLength": 1,
                        "description": "Only the call with this ID.",
                    },
                    "created_after": {
                        "type": "string",
                        "description": "ISO 8601 timestamp; calls created after it.",
                    },
                    "created_before": {
                        "type": "string",
                        "description": "ISO 8601 timestamp; calls created before it.",
                    },
                    "updated_after": {
                        "type": "string",
                        "description": "ISO 8601 timestamp; calls updated after it.",
                    },
                    "updated_before": {
                        "type": "string",
                        "description": "ISO 8601 timestamp; calls updated before it.",
                    },
                    "limit": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 1000,
                        "description": "Most calls to return. Vapi defaults to 100.",
                    },
                },
                (),
            ),
            tool(
                _UPDATE,
                "Set the reference name Vapi stores on a call, for example a lead "
                "or contact reference.",
                {
                    "call_id": call_id,
                    "name": {
                        "type": "string",
                        "minLength": 1,
                        "maxLength": 200,
                        "description": "New reference name for the call.",
                    },
                },
                ("call_id", "name"),
            ),
            tool(
                _DELETE,
                "Delete a Vapi call record by ID.",
                {"call_id": call_id},
                ("call_id",),
            ),
            self.event_tool(),
        ]

    def _execute(self, action: str, params: dict) -> AdapterResult:
        if action == _CREATE:
            body: dict = {
                "assistantId": text(params, "assistant_id", self.key),
                "phoneNumberId": text(params, "phone_number_id", self.key),
                "customer": {"number": text(params, "to_number", self.key, E164)},
            }
            name = optional_text(params, "name", self.key, r".{1,200}")
            if name is not None:
                body["name"] = name
            metadata = string_map(self.key, params.get("metadata"), "metadata")
            if metadata is not None:
                body["metadata"] = metadata
            response = self.call(
                "POST", "/call", headers=self._headers(), json=body
            )
            return accepted(self, action, self.json(response), "id")
        if action == _LIST:
            return self._list(action, params)
        if action == _EVENT:
            return self.call_event(action, params)
        call_id = path_segment(self.key, params.get("call_id"), "call_id")
        if action == _GET:
            return self._record(
                action, self.call("GET", f"/call/{call_id}", headers=self._headers())
            )
        if action == _UPDATE:
            name = text(params, "name", self.key, r".{1,200}")
            response = self.call(
                "PATCH",
                f"/call/{call_id}",
                headers=self._headers(),
                json={"name": name},
            )
            return self._record(action, response)
        response = self.call("DELETE", f"/call/{call_id}", headers=self._headers())
        payload = self.json(response)
        if payload.get("id") != call_id:
            raise IntegrationError(f"{self.key}: response does not match the call")
        return self.result(action, call_id, payload)

    def map_event(self, payload: dict, received_at: object) -> dict:
        return vapi_call_event(self.key, payload, received_at)

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self.secret('VAPI_API_KEY')}"}

    def _record(self, action: str, response: httpx.Response) -> AdapterResult:
        payload = self.json(response)
        if not isinstance(payload.get("id"), str) or not payload["id"].strip():
            raise IntegrationError(f"{self.key}: response missing call id")
        if not isinstance(payload.get("status"), str) or not payload["status"].strip():
            raise IntegrationError(f"{self.key}: response missing call status")
        return self.result(action, payload["id"], payload)

    def _list(self, action: str, params: dict) -> AdapterResult:
        query: dict[str, str | int] = {}
        for name, field in _FILTERS.items():
            value = optional_text(params, name, self.key, r"[A-Za-z0-9_-]{1,128}")
            if value is not None:
                query[field] = value
        for name, field in _WINDOWS.items():
            value = optional_iso(params, name, self.key)
            if value is not None:
                query[field] = value
        if params.get("limit") is not None:
            query["limit"] = count(params, "limit", self.key, 1, 1000)
        response = self.call("GET", "/call", headers=self._headers(), params=query)
        return self.result(action, "", {"calls": json_array(self, response)})


ADAPTER = VapiAdapter()
