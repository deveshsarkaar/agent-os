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
    "google_calendar_find_visit_slots": (
        _SlotWindow,
        "List free visit slots in a window, from the calendar's busy blocks.",
    ),
    "google_calendar_create_visit_event": (
        _EventCreate,
        "Create a visit event with the lead as attendee and optional reminders.",
    ),
    "google_calendar_update_visit_event": (
        _EventUpdate,
        "Move or edit an existing visit event, e.g. to reschedule it.",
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
        body: dict = {}
        for name in ("summary", "location", "description"):
            value = getattr(args, name)
            if value is not None:
                body[name] = value
        for field, name in (("starts_at", "start"), ("ends_at", "end")):
            value = getattr(args, field)
            if value is not None:
                body[name] = {"dateTime": value.isoformat(), "timeZone": zone}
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


ADAPTER = GoogleCalendarAdapter()
