"""Google Calendar v3 visit scheduling: free slots, events and reminders.

Auth is a short-lived OAuth access token (``GOOGLE_CALENDAR_ACCESS_TOKEN``);
refreshing it belongs to the connector layer (``app.connectors.google``), so
this adapter never stores, refreshes or logs one. ``GOOGLE_CALENDAR_ID``
selects the calendar (``primary`` when unset) and ``GOOGLE_CALENDAR_TIME_ZONE``
sets the IANA zone used for slot search and event times (``Asia/Kolkata`` when
unset).

A visit event always names one attendee email, and ``send_updates`` defaults to
``all`` so the lead receives the invitation; callers that only want the
calendar entry pass ``none``. Nothing here fakes success: a created event is
only reported when the provider returns its event ID, and a cancelled event is
reported with the ID the caller supplied.

A reschedule moves the visit, not just one of its edges: when the caller gives
only the new start (or only the new end), the adapter reads the event first and
keeps the visit's length. A caller that supplies its own event ID on creation
makes the create safe to retry - Google answers a repeat of the same ID with a
conflict instead of a second visit.
"""

import os
import re
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from .base import Adapter, AdapterResult, IntegrationError

IST = timezone(timedelta(hours=5, minutes=30))
_CALENDAR_ID = re.compile(r"^[A-Za-z0-9@._%+\-]{1,256}$")
_EVENT_ID = re.compile(r"^[A-Za-z0-9_\-]{5,1024}$")
# A client-chosen event ID: Google's own rule is base32hex, 5 to 1024 characters.
_CLIENT_EVENT_ID = re.compile(r"^[a-v0-9]{5,1024}$")
_TIME_ZONE = re.compile(r"^[A-Za-z][A-Za-z0-9_+\-]*(?:/[A-Za-z0-9_+\-]+){0,2}$")


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must include a UTC offset")
    return value


class _SlotWindow(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    time_min: datetime
    time_max: datetime
    slot_minutes: Annotated[int, Field(ge=5, le=480)] = 30
    max_slots: Annotated[int, Field(ge=1, le=50)] = 10

    @field_validator("time_min", "time_max")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime) -> datetime:
        return _aware(value)

    @model_validator(mode="after")
    def _window_is_forward(self) -> "_SlotWindow":
        if self.time_max <= self.time_min:
            raise ValueError("time_max must be after time_min")
        return self


class _EventList(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    time_min: datetime
    time_max: datetime
    query: Annotated[str, Field(min_length=1, max_length=200)] | None = None
    max_results: Annotated[int, Field(ge=1, le=50)] = 10

    @field_validator("time_min", "time_max")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime) -> datetime:
        return _aware(value)

    @model_validator(mode="after")
    def _window_is_forward(self) -> "_EventList":
        if self.time_max <= self.time_min:
            raise ValueError("time_max must be after time_min")
        return self


class _EventCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    summary: Annotated[str, Field(min_length=1, max_length=300)]
    starts_at: datetime
    ends_at: datetime
    attendee_email: EmailStr
    location: Annotated[str, Field(max_length=500)] | None = None
    description: Annotated[str, Field(max_length=2000)] | None = None
    reminder_minutes: Annotated[list[Annotated[int, Field(ge=0, le=40320)]], Field(max_length=5)] | None = None
    send_updates: Literal["all", "externalOnly", "none"] = "all"
    event_id: Annotated[str, Field(pattern=_CLIENT_EVENT_ID.pattern)] | None = None

    @field_validator("starts_at", "ends_at")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime) -> datetime:
        return _aware(value)

    @model_validator(mode="after")
    def _event_is_forward(self) -> "_EventCreate":
        if self.ends_at <= self.starts_at:
            raise ValueError("ends_at must be after starts_at")
        return self


class _EventUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    event_id: Annotated[str, Field(pattern=_EVENT_ID.pattern)]
    summary: Annotated[str, Field(min_length=1, max_length=300)] | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    attendee_email: EmailStr | None = None
    location: Annotated[str, Field(max_length=500)] | None = None
    description: Annotated[str, Field(max_length=2000)] | None = None
    reminder_minutes: Annotated[list[Annotated[int, Field(ge=0, le=40320)]], Field(max_length=5)] | None = None
    send_updates: Literal["all", "externalOnly", "none"] = "all"

    @field_validator("starts_at", "ends_at")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime | None) -> datetime | None:
        return None if value is None else _aware(value)

    @model_validator(mode="after")
    def _has_a_change(self) -> "_EventUpdate":
        changes = self.model_dump(exclude_none=True, exclude={"event_id", "send_updates"})
        if not changes:
            raise ValueError("nothing to update")
        if "starts_at" in changes and "ends_at" in changes and self.ends_at <= self.starts_at:
            raise ValueError("ends_at must be after starts_at")
        return self


class _EventCancel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    event_id: Annotated[str, Field(pattern=_EVENT_ID.pattern)]
    send_updates: Literal["all", "externalOnly", "none"] = "all"


_ACTIONS = {
    "google_calendar_list_visit_events": (
        _EventList,
        "List the visits already on the calendar in a window, with their event IDs, "
        "so one can be rescheduled or cancelled.",
    ),
    "google_calendar_find_visit_slots": (
        _SlotWindow,
        "List free visit slots in a window, from the calendar's busy blocks.",
    ),
    "google_calendar_create_visit_event": (
        _EventCreate,
        "Create a visit event with the lead as attendee and optional reminders. "
        "Pass an event_id of your own to make the create safe to retry.",
    ),
    "google_calendar_update_visit_event": (
        _EventUpdate,
        "Move or edit an existing visit event, e.g. to reschedule it. With only the new "
        "start (or only the new end) the visit keeps its length.",
    ),
    "google_calendar_cancel_visit_event": (
        _EventCancel,
        "Cancel a visit event and notify its attendees.",
    ),
}


class GoogleCalendarAdapter(Adapter):
    key = "google_calendar"
    department = "sales"
    auth = ("GOOGLE_CALENDAR_ACCESS_TOKEN",)
    base_url = "https://www.googleapis.com/calendar/v3"

    def tools(self) -> list[dict]:
        return [
            {
                "name": name,
                "description": description,
                "input_schema": model.model_json_schema(),
            }
            for name, (model, description) in _ACTIONS.items()
        ]

    def _execute(self, action: str, params: dict) -> AdapterResult:
        model = _ACTIONS[action][0]
        try:
            args = model.model_validate(params)
        except ValidationError:
            raise IntegrationError(f"{self.key}: invalid input for {action}") from None
        calendar = self._calendar()
        if isinstance(args, _EventList):
            return self._list(action, args, calendar)
        if isinstance(args, _SlotWindow):
            return self._find_slots(action, args, calendar)
        if isinstance(args, _EventCreate):
            return self._create(action, args, calendar)
        if isinstance(args, _EventUpdate):
            return self._update(action, args, calendar)
        return self._cancel(action, args, calendar)

    def _calendar(self) -> str:
        calendar = (os.getenv("GOOGLE_CALENDAR_ID", "") or "primary").strip()
        if not _CALENDAR_ID.fullmatch(calendar) or ".." in calendar:
            raise IntegrationError(f"{self.key}: invalid configured calendar ID")
        return calendar

    def _zone(self) -> str:
        zone = (os.getenv("GOOGLE_CALENDAR_TIME_ZONE", "") or "Asia/Kolkata").strip()
        if not _TIME_ZONE.fullmatch(zone):
            raise IntegrationError(f"{self.key}: invalid configured time zone")
        return zone

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self.secret(self.auth[0])}"}

    def _list(self, action: str, args: _EventList, calendar: str) -> AdapterResult:
        zone = self._zone()
        params = {
            "timeMin": args.time_min.isoformat(),
            "timeMax": args.time_max.isoformat(),
            "timeZone": zone,
            "singleEvents": "true",
            "orderBy": "startTime",
            "maxResults": str(args.max_results),
        }
        if args.query is not None:
            params["q"] = args.query
        raw = self.json(
            self.call("GET", f"/calendars/{calendar}/events",
                      headers=self._headers(), params=params)
        )
        items = raw.get("items", [])
        if not isinstance(items, list):
            raise IntegrationError(f"{self.key}: response lacks the event list")
        events = []
        for item in items:
            if not isinstance(item, dict):
                raise IntegrationError(f"{self.key}: malformed event in response")
            if item.get("status") == "cancelled":
                continue
            event_id = item.get("id")
            if not isinstance(event_id, str) or not _EVENT_ID.fullmatch(event_id):
                raise IntegrationError(f"{self.key}: response lacks an event ID")
            summary = item.get("summary")
            events.append({
                "event_id": event_id,
                "summary": summary if isinstance(summary, str) else "",
                "start": self._moment(item.get("start"), "start"),
                "end": self._moment(item.get("end"), "end"),
                "attendees": [
                    attendee["email"]
                    for attendee in item.get("attendees") or []
                    if isinstance(attendee, dict) and isinstance(attendee.get("email"), str)
                ],
            })
        return self.result(action, None, {
            "calendar_id": calendar,
            "time_zone": zone,
            "time_min": args.time_min.isoformat(),
            "time_max": args.time_max.isoformat(),
            "events": events,
        })

    def _find_slots(self, action: str, args: _SlotWindow, calendar: str) -> AdapterResult:
        zone = self._zone()
        raw = self.json(
            self.call(
                "POST",
                "/freeBusy",
                headers=self._headers(),
                json={
                    "timeMin": args.time_min.isoformat(),
                    "timeMax": args.time_max.isoformat(),
                    "timeZone": zone,
                    "items": [{"id": calendar}],
                },
            )
        )
        entry = (raw.get("calendars") or {}).get(calendar)
        if not isinstance(entry, dict):
            raise IntegrationError(f"{self.key}: response lacks calendar busy data")
        if entry.get("errors"):
            raise IntegrationError(f"{self.key}: calendar access refused")
        busy = []
        for block in entry.get("busy") or []:
            try:
                start = datetime.fromisoformat(str(block["start"]).replace("Z", "+00:00"))
                end = datetime.fromisoformat(str(block["end"]).replace("Z", "+00:00"))
            except (KeyError, TypeError, ValueError):
                raise IntegrationError(f"{self.key}: malformed busy interval") from None
            if start.tzinfo is None or end.tzinfo is None:
                raise IntegrationError(f"{self.key}: malformed busy interval")
            busy.append((start, end))
        step = timedelta(minutes=args.slot_minutes)
        cursor = args.time_min
        slots = []
        while cursor + step <= args.time_max and len(slots) < args.max_slots:
            slot_end = cursor + step
            if not any(start < slot_end and cursor < end for start, end in busy):
                slots.append(cursor)
            cursor = slot_end
        return self.result(action, None, {
            "calendar_id": calendar,
            "time_zone": zone,
            "time_min": args.time_min.isoformat(),
            "time_max": args.time_max.isoformat(),
            "slot_minutes": args.slot_minutes,
            "busy": [{"start": start.isoformat(), "end": end.isoformat()} for start, end in busy],
            "slots": [slot.isoformat() for slot in slots],
        })

    def _create(self, action: str, args: _EventCreate, calendar: str) -> AdapterResult:
        zone = self._zone()
        body: dict = {
            "summary": args.summary,
            "start": {"dateTime": args.starts_at.isoformat(), "timeZone": zone},
            "end": {"dateTime": args.ends_at.isoformat(), "timeZone": zone},
            "attendees": [{"email": str(args.attendee_email)}],
        }
        if args.event_id is not None:
            body["id"] = args.event_id
        if args.location:
            body["location"] = args.location
        if args.description:
            body["description"] = args.description
        if args.reminder_minutes:
            body["reminders"] = {
                "useDefault": False,
                "overrides": [{"method": "popup", "minutes": value}
                              for value in args.reminder_minutes],
            }
        raw = self.json(
            self.call("POST", f"/calendars/{calendar}/events", headers=self._headers(),
                      params={"sendUpdates": args.send_updates}, json=body)
        )
        return self.result(action, self._event_id(raw), raw)

    def _update(self, action: str, args: _EventUpdate, calendar: str) -> AdapterResult:
        zone = self._zone()
        starts_at, ends_at = self._moved_window(args, calendar)
        body: dict = {}
        for name in ("summary", "location", "description"):
            value = getattr(args, name)
            if value is not None:
                body[name] = value
        if starts_at is not None:
            body["start"] = {"dateTime": starts_at.isoformat(), "timeZone": zone}
        if ends_at is not None:
            body["end"] = {"dateTime": ends_at.isoformat(), "timeZone": zone}
        if args.attendee_email is not None:
            body["attendees"] = [{"email": str(args.attendee_email)}]
        if args.reminder_minutes is not None:
            body["reminders"] = {
                "useDefault": False,
                "overrides": [{"method": "popup", "minutes": value}
                              for value in args.reminder_minutes],
            }
        raw = self.json(
            self.call("PATCH", f"/calendars/{calendar}/events/{args.event_id}",
                      headers=self._headers(),
                      params={"sendUpdates": args.send_updates}, json=body)
        )
        return self.result(action, self._event_id(raw), raw)

    def _cancel(self, action: str, args: _EventCancel, calendar: str) -> AdapterResult:
        response = self.call("DELETE", f"/calendars/{calendar}/events/{args.event_id}",
                             headers=self._headers(),
                             params={"sendUpdates": args.send_updates})
        # events.delete answers 204 with no body; the caller-supplied ID is the
        # only reference a successful cancellation has.
        if response.status_code == 204:
            return self.result(action, args.event_id,
                               {"event_id": args.event_id, "status": "cancelled"})
        return self.result(action, self._event_id(self.json(response)),
                           {"event_id": args.event_id, "status": "cancelled"})

    def _event_id(self, raw: dict) -> str:
        event_id = raw.get("id")
        if not isinstance(event_id, str) or not _EVENT_ID.fullmatch(event_id):
            raise IntegrationError(f"{self.key}: response did not confirm an event ID")
        return event_id

    def _moved_window(self, args: _EventUpdate, calendar: str) -> tuple[datetime | None, datetime | None]:
        """The start and end to write, keeping the visit's length on a one-sided move."""
        starts_at, ends_at = args.starts_at, args.ends_at
        if (starts_at is None) == (ends_at is None):
            return starts_at, ends_at
        current_start, current_end = self._existing_window(calendar, args.event_id)
        length = current_end - current_start
        if length <= timedelta(0):
            raise IntegrationError(f"{self.key}: existing event has no usable length")
        if starts_at is None:
            return ends_at - length, ends_at
        return starts_at, starts_at + length

    def _existing_window(self, calendar: str, event_id: str) -> tuple[datetime, datetime]:
        """Read the event's current times, so a one-sided move keeps its length."""
        raw = self.json(
            self.call("GET", f"/calendars/{calendar}/events/{event_id}",
                      headers=self._headers(), params={"fields": "start,end"})
        )
        window = []
        for name in ("start", "end"):
            block = raw.get(name)
            value = block.get("dateTime") if isinstance(block, dict) else None
            if not isinstance(value, str):
                raise IntegrationError(f"{self.key}: only a timed event can be moved")
            try:
                moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError:
                raise IntegrationError(f"{self.key}: malformed event time") from None
            if moment.tzinfo is None:
                raise IntegrationError(f"{self.key}: malformed event time")
            window.append(moment)
        return window[0], window[1]

    def _moment(self, block: object, name: str) -> str:
        value = block.get("dateTime") or block.get("date") if isinstance(block, dict) else None
        if not isinstance(value, str) or not value.strip():
            raise IntegrationError(f"{self.key}: malformed event {name}")
        return value


ADAPTER = GoogleCalendarAdapter()
