"""Meeting confirmation through Google Calendar + Gmail (M-PROD-05).

Confirming a meeting creates one Calendar event and sends one Gmail
confirmation to the attendee. Idempotency state (external ids + progress)
is stored in the existing tenant-scoped ``event_outbox`` payload under kind
``google.meeting_confirmation`` — the meetings table has no payload/external
-id columns and adding a table/columns sits outside this ticket's fence
(a new tenant table must also join ``app.db.RLS_TENANT_TABLES``).

Progress is committed after the Calendar step, before Gmail, so a Gmail
failure (or a re-confirm) never creates a second event. The Calendar event
id is also deterministic per tenant+meeting, so even a crash between the
Google create and the local commit resolves to the same event (HTTP 409
from Google is treated as "already created" with that known id). Gmail has
no idempotency key; the stored message id guards every re-confirm after a
successful send.

When Google is not connected for the tenant the confirm is an honest
``dry_run``: nothing is sent, no idempotency record is marked done, and a
later confirm after connecting performs the real send.
"""
from __future__ import annotations

import base64
import hashlib
import json
from datetime import datetime, timezone
from email.message import EmailMessage
from typing import Any, Dict, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..connectors.google import (GoogleClient, GoogleError, connection_status)
from ..models import EventOutbox, Meeting

CONFIRM_KIND = "google.meeting_confirmation"
DRY_RUN_KIND = "google.meeting_confirmation_dry_run"


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def deterministic_event_id(tenant_id: int, meeting_id: int) -> str:
    # Calendar event ids allow [a-v0-9]; a hex digest is a subset of that.
    digest = hashlib.sha256(
        ("agent-os:%d:%d" % (tenant_id, meeting_id)).encode()).hexdigest()
    return "aos" + digest[:32]


def _record(db: Session, tenant_id: int, meeting_id: int) -> Optional[EventOutbox]:
    rows = db.scalars(select(EventOutbox).where(
        EventOutbox.tenant_id == tenant_id,
        EventOutbox.kind == CONFIRM_KIND).order_by(EventOutbox.id.desc())).all()
    for row in rows:
        try:
            payload = json.loads(row.payload or "{}")
        except ValueError:
            continue
        if payload.get("meeting_id") == meeting_id:
            return row
    return None


def _save(db: Session, tenant_id: int, meeting_id: int,
          payload: Dict[str, Any], row: Optional[EventOutbox]) -> EventOutbox:
    payload = {"meeting_id": meeting_id, **payload}
    if row is None:
        row = EventOutbox(tenant_id=tenant_id, kind=CONFIRM_KIND,
                          payload=json.dumps(payload, ensure_ascii=False))
        db.add(row)
    else:
        row.payload = json.dumps(payload, ensure_ascii=False)
    db.commit()
    return row


def _calendar_event(meeting: Meeting, title: str, starts_at: datetime,
                    ends_at: datetime, attendee_email: str,
                    attendee_name: str, description: str) -> Dict[str, Any]:
    attendee: Dict[str, Any] = {"email": attendee_email}
    if attendee_name:
        attendee["displayName"] = attendee_name
    event: Dict[str, Any] = {
        "id": deterministic_event_id(meeting.tenant_id, meeting.id),
        "summary": title,
        "start": {"dateTime": _aware(starts_at).isoformat()},
        "end": {"dateTime": _aware(ends_at).isoformat()},
        "attendees": [attendee],
        "extendedProperties": {"private": {
            "agent_os_meeting_id": str(meeting.id),
            "agent_os_tenant_id": str(meeting.tenant_id)}},
    }
    if description:
        event["description"] = description
    return event


def _gmail_raw(title: str, starts_at: datetime, ends_at: datetime,
               attendee_email: str, attendee_name: str,
               description: str, calendar_event_id: str) -> str:
    mail = EmailMessage()
    mail["To"] = ("%s <%s>" % (attendee_name, attendee_email)
                  if attendee_name else attendee_email)
    mail["Subject"] = "Meeting confirmed: %s" % title
    lines = ["Your meeting is confirmed.", "",
             "Title: %s" % title,
             "Starts: %s" % _aware(starts_at).isoformat(),
             "Ends: %s" % _aware(ends_at).isoformat()]
    if description:
        lines += ["", description]
    if calendar_event_id:
        lines += ["", "Calendar event id: %s" % calendar_event_id]
    mail.set_content("\n".join(lines) + "\n")
    return base64.urlsafe_b64encode(mail.as_bytes()).decode()


def confirm_meeting(db: Session, meeting: Meeting, *, title: str,
                    starts_at: datetime, ends_at: datetime,
                    attendee_email: str, attendee_name: str = "",
                    description: str = "",
                    client: Optional[GoogleClient] = None) -> Dict[str, Any]:
    """Confirm ``meeting`` once; safe to call again with the same meeting."""
    tenant_id = meeting.tenant_id
    row = _record(db, tenant_id, meeting.id)
    state: Dict[str, Any] = {}
    if row is not None:
        try:
            state = json.loads(row.payload or "{}")
        except ValueError:
            state = {}
    if state.get("status") == "confirmed" and state.get("calendar_event_id") \
            and state.get("gmail_message_id"):
        return {"status": "confirmed", "idempotent": True,
                "meeting_id": meeting.id,
                "calendar_event_id": state["calendar_event_id"],
                "gmail_message_id": state["gmail_message_id"]}

    connection = connection_status(tenant_id)
    if connection["status"] != "connected":
        db.add(EventOutbox(
            tenant_id=tenant_id, kind=DRY_RUN_KIND,
            payload=json.dumps(
                {"meeting_id": meeting.id, "status": "dry_run",
                 "reason": connection["reason"],
                 "missing_env": connection["missing_env"]},
                ensure_ascii=False)))
        db.commit()
        return {"status": "dry_run", "idempotent": False,
                "meeting_id": meeting.id, "reason": connection["reason"],
                "missing_env": connection["missing_env"],
                "calendar_event_id": state.get("calendar_event_id"),
                "gmail_message_id": state.get("gmail_message_id")}

    google = client or GoogleClient()
    calendar_event_id = str(state.get("calendar_event_id") or "")
    gmail_message_id = str(state.get("gmail_message_id") or "")
    base = {"attendee_email": attendee_email,
            "starts_at": _aware(starts_at).isoformat(),
            "ends_at": _aware(ends_at).isoformat()}
    try:
        access_token = google.access_token(tenant_id)
        if not calendar_event_id:
            event = _calendar_event(meeting, title, starts_at, ends_at,
                                    attendee_email, attendee_name, description)
            try:
                created = google.create_calendar_event(access_token, event)
                calendar_event_id = str(created.get("id") or event["id"])
            except GoogleError as exc:
                if exc.status != 409:
                    raise
                calendar_event_id = event["id"]  # deterministic id already exists
            row = _save(db, tenant_id, meeting.id,
                        {**base, "status": "calendar_created",
                         "calendar_event_id": calendar_event_id,
                         "gmail_message_id": gmail_message_id or None}, row)
        if not gmail_message_id:
            raw = _gmail_raw(title, starts_at, ends_at, attendee_email,
                             attendee_name, description, calendar_event_id)
            sent = google.send_gmail(access_token, raw)
            gmail_message_id = str(sent.get("id") or "")
            if not gmail_message_id:
                raise GoogleError("google_unavailable",
                                  "gmail did not return a message id")
    except GoogleError as exc:
        _save(db, tenant_id, meeting.id,
              {**base, "status": "failed", "error_code": exc.code,
               "calendar_event_id": calendar_event_id or None,
               "gmail_message_id": gmail_message_id or None}, row)
        raise
    _save(db, tenant_id, meeting.id,
          {**base, "status": "confirmed",
           "calendar_event_id": calendar_event_id,
           "gmail_message_id": gmail_message_id}, row)
    return {"status": "confirmed", "idempotent": False,
            "meeting_id": meeting.id,
            "calendar_event_id": calendar_event_id,
            "gmail_message_id": gmail_message_id}
