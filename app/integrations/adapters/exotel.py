"""Exotel Voice v1: connect two numbers, read one call, list records, read events."""

from datetime import datetime, timedelta

from ._call_events import CallEventMixin, exotel_call_event
from ._calling import (
    E164,
    accepted,
    account_segment,
    count,
    https_url,
    optional_text,
    path_segment,
    phone,
    text,
    tool,
)
from .base import Adapter, AdapterResult, IntegrationError

_CONNECT = "exotel_connect_call"
_GET = "exotel_get_call"
_LIST = "exotel_list_calls"
_EVENT = "exotel_call_event"

_HOSTS = {"singapore": "https://api.exotel.com", "mumbai": "https://api.in.exotel.com"}
_STATUS = r"completed|failed|busy|no-answer"
_CURSOR = r"[A-Za-z0-9_.=+/~-]{1,512}"
_LOCAL_TIME = r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}"
_FORMAT = "%Y-%m-%d %H:%M:%S"
_MAX_WINDOW = timedelta(days=31)


class ExotelAdapter(CallEventMixin, Adapter):
    key = "exotel"
    department = "calling"
    auth = ("EXOTEL_ACCOUNT_SID", "EXOTEL_API_KEY", "EXOTEL_API_TOKEN", "EXOTEL_REGION")
    base_url = _HOSTS["singapore"]

    provider = "exotel"
    webhook_secret_env = "EXOTEL_WEBHOOK_SECRET"
    event_action = _EVENT
    display = "Exotel"

    def tools(self) -> list[dict]:
        return [
            tool(
                _CONNECT,
                "Call an agent's number first, then dial and connect the "
                "customer's number.",
                {
                    "from_number": phone("Agent's number to dial first, in E.164."),
                    "to_number": phone("Customer's number in E.164."),
                    "caller_id": {
                        "type": "string",
                        "minLength": 1,
                        "description": "ExoPhone virtual number.",
                    },
                    "status_callback": {
                        "type": "string",
                        "description": "HTTPS URL Exotel POSTs the call status "
                        "to when the call reaches a terminal state.",
                    },
                    "status_callback_json": {
                        "type": "boolean",
                        "description": "Ask Exotel for a JSON callback body "
                        "instead of its default form encoding.",
                    },
                    "status_callback_events": {
                        "type": "string",
                        "enum": ["terminal", "answered", "both"],
                        "description": "Which callbacks to receive: only the "
                        "terminal status, the answered event as well, or both.",
                    },
                    "custom_field": {
                        "type": "string",
                        "description": "Up to 128 characters of reference data "
                        "(for example a lead id) Exotel echoes back in the "
                        "status callback.",
                    },
                    "time_limit": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 14400,
                        "description": "Maximum call duration in seconds.",
                    },
                },
                ("from_number", "to_number", "caller_id"),
            ),
            tool(
                _GET,
                "Read one Exotel call: status, duration, price, recording and, "
                "with details, per-leg information.",
                {
                    "call_sid": {
                        "type": "string",
                        "minLength": 1,
                        "maxLength": 64,
                        "description": "Exotel call SID.",
                    },
                    "details": {
                        "type": "boolean",
                        "description": "Include per-leg information.",
                    },
                },
                ("call_sid",),
            ),
            tool(
                _LIST,
                "List Exotel call records for one DateCreated window, optionally "
                "filtered by status, page size or cursor.",
                {
                    "created_from": {
                        "type": "string",
                        "description": "Window start, account-local "
                        "'YYYY-MM-DD HH:MM:SS'. Exotel rejects an open-ended range.",
                    },
                    "created_to": {
                        "type": "string",
                        "description": "Window end, account-local "
                        "'YYYY-MM-DD HH:MM:SS'. At most 31 days after the start.",
                    },
                    "status": {
                        "type": "string",
                        "enum": ["completed", "failed", "busy", "no-answer"],
                        "description": "Only calls in this state.",
                    },
                    "page_size": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 100,
                        "description": "Records per page. Exotel defaults to 50.",
                    },
                    "after": {
                        "type": "string",
                        "description": "NextPageUri cursor for the following page.",
                    },
                    "before": {
                        "type": "string",
                        "description": "PrevPageUri cursor for the previous page.",
                    },
                },
                ("created_from", "created_to"),
            ),
            self.event_tool(),
        ]

    def _execute(self, action: str, params: dict) -> AdapterResult:
        if action == _CONNECT:
            return self._connect(action, params)
        if action == _GET:
            return self._get(action, params)
        if action == _EVENT:
            return self.call_event(action, params)
        return self._list(action, params)

    def _host(self) -> str:
        region = self.secret("EXOTEL_REGION").strip().lower()
        if region not in _HOSTS:
            raise IntegrationError(
                f"{self.key}: EXOTEL_REGION must be singapore or mumbai"
            )
        return _HOSTS[region]

    def _account(self) -> str:
        return account_segment(self.key, self.secret("EXOTEL_ACCOUNT_SID"))

    def _connect(self, action: str, params: dict) -> AdapterResult:
        account = self._account()
        response = self.call(
            "POST",
            f"/v1/Accounts/{account}/Calls/connect",
            base_url=self._host(),
            auth=(self.secret("EXOTEL_API_KEY"), self.secret("EXOTEL_API_TOKEN")),
            headers={"Accept": "application/json"},
            data=self._connect_form(params),
        )
        return accepted(self, action, self.json(response), "Call", "Sid")

    def _connect_form(self, params: dict) -> dict:
        form: dict = {
            "From": text(params, "from_number", self.key, E164),
            "To": text(params, "to_number", self.key, E164),
            "CallerId": text(params, "caller_id", self.key),
        }
        callback = optional_text(params, "status_callback", self.key)
        if callback is not None:
            form["StatusCallback"] = https_url(self.key, callback, "status_callback")
            if params.get("status_callback_json") is True:
                form["StatusCallbackContentType"] = "application/json"
            events = _callback_events(params.get("status_callback_events"))
            if events:
                form["StatusCallbackEvents"] = events
        elif params.get("status_callback_json") is True or params.get(
            "status_callback_events"
        ) is not None:
            raise IntegrationError(
                f"{self.key}: status_callback is required with its options"
            )
        custom = optional_text(params, "custom_field", self.key, r".{1,128}")
        if custom is not None:
            form["CustomField"] = custom
        if params.get("time_limit") is not None:
            form["TimeLimit"] = str(count(params, "time_limit", self.key, 1, 14400))
        return form

    def map_event(self, payload: dict, received_at: object) -> dict:
        return exotel_call_event(self.key, payload, received_at)

    def _get(self, action: str, params: dict) -> AdapterResult:
        account = self._account()
        call_sid = path_segment(self.key, params.get("call_sid"), "call_sid")
        query = {"details": "true"} if params.get("details") is True else None
        response = self.call(
            "GET",
            f"/v1/Accounts/{account}/Calls/{call_sid}.json",
            base_url=self._host(),
            auth=(self.secret("EXOTEL_API_KEY"), self.secret("EXOTEL_API_TOKEN")),
            headers={"Accept": "application/json"},
            params=query,
        )
        payload = self.json(response)
        call = payload.get("Call")
        if not isinstance(call, dict):
            raise IntegrationError(f"{self.key}: response missing call")
        if not isinstance(call.get("Sid"), str) or not call["Sid"].strip():
            raise IntegrationError(f"{self.key}: response missing call SID")
        if not isinstance(call.get("Status"), str) or not call["Status"].strip():
            raise IntegrationError(f"{self.key}: response missing call status")
        return self.result(action, call["Sid"], payload)

    def _list(self, action: str, params: dict) -> AdapterResult:
        account = self._account()
        query = {"DateCreated": _window(params)}
        status = optional_text(params, "status", self.key, _STATUS)
        if status is not None:
            query["Status"] = status
        if params.get("page_size") is not None:
            query["PageSize"] = str(count(params, "page_size", self.key, 1, 100))
        for name, field in (("after", "After"), ("before", "Before")):
            cursor = optional_text(params, name, self.key, _CURSOR)
            if cursor is not None:
                query[field] = cursor
        response = self.call(
            "GET",
            f"/v1/Accounts/{account}/Calls.json",
            base_url=self._host(),
            auth=(self.secret("EXOTEL_API_KEY"), self.secret("EXOTEL_API_TOKEN")),
            headers={"Accept": "application/json"},
            params=query,
        )
        payload = self.json(response)
        if not isinstance(payload.get("Calls"), list):
            raise IntegrationError(f"{self.key}: response missing calls")
        return self.result(action, "", payload)


def _callback_events(value: object) -> list[str]:
    """Read which callbacks to subscribe to; Exotel takes a list of event names."""
    if value is None:
        return []
    if value == "terminal":
        return ["terminal"]
    if value == "answered":
        return ["answered"]
    if value == "both":
        return ["terminal", "answered"]
    raise IntegrationError(
        "exotel: status_callback_events must be terminal, answered or both"
    )


def _window(params: dict) -> str:
    """Build the DateCreated range Exotel accepts, in account-local time."""
    start = _local_time(params, "created_from")
    end = _local_time(params, "created_to")
    first = datetime.strptime(start, _FORMAT)
    last = datetime.strptime(end, _FORMAT)
    if first >= last:
        raise IntegrationError("exotel: created_from must be before created_to")
    if last - first > _MAX_WINDOW:
        raise IntegrationError("exotel: DateCreated window must be 31 days or less")
    return f"gte:{start};lte:{end}"


def _local_time(params: dict, name: str) -> str:
    value = text(params, name, "exotel", _LOCAL_TIME).replace("T", " ")
    try:
        datetime.strptime(value, _FORMAT)
    except ValueError:
        raise IntegrationError(f"exotel: invalid or missing {name}") from None
    return value


ADAPTER = ExotelAdapter()
