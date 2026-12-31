"""Site-visit message content shared by the outreach adapters.

Three lifecycle messages cover a property visit: ``confirmation`` when the
slot is booked, ``reminder`` shortly before it, and ``no_show_recovery`` when
the lead did not turn up. WhatsApp providers that only deliver pre-approved
templates keep the prose on their side and receive these values as ordered
body parameters. Email carries the copy below.

The parameter order is fixed and public, so an approved template can be
written against it once:

    {{1}} lead name, {{2}} property name, {{3}} visit time,
    {{4}} agent name, {{5}} reschedule URL
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from html import escape
from urllib.parse import urlsplit

VISIT_KINDS = ("confirmation", "reminder", "no_show_recovery")
PARAMETER_ORDER = (
    "lead_name",
    "property_name",
    "visit_time",
    "agent_name",
    "reschedule_url",
)

# Visit times are always quoted to the lead in India Standard Time, the zone
# the packs and the sales team work in.
IST = timezone(timedelta(hours=5, minutes=30))
_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
           "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


class VisitInputError(ValueError):
    """Visit details are missing, malformed or unsafe to put in a message."""


#: One plain address. A display name, a comma-separated list or an angle-bracket
#: form is refused: a visit message goes to exactly one lead.
_EMAIL = re.compile(r"[^@\s,;<>]{1,64}@[^@\s,;<>]{1,190}\.[A-Za-z]{2,}")


@dataclass(frozen=True)
class VisitMessage:
    """One visit, already validated and ready to render."""

    lead_name: str
    property_name: str
    starts_at: datetime
    agent_name: str
    reschedule_url: str

    @property
    def visit_time(self) -> str:
        return format_visit_time(self.starts_at)


def _text(params: dict, field: str, limit: int) -> str:
    value = params.get(field)
    if not isinstance(value, str):
        raise VisitInputError(f"{field} is required")
    value = value.strip()
    if not value or len(value) > limit:
        raise VisitInputError(f"{field} must be 1 to {limit} characters")
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise VisitInputError(f"{field} must not contain control characters")
    return value


def _reschedule_url(value: object) -> str:
    if not isinstance(value, str):
        raise VisitInputError("reschedule_url is required")
    value = value.strip()
    if not value:
        raise VisitInputError("reschedule_url is required")
    if len(value) > 2048 or any(char.isspace() for char in value):
        raise VisitInputError("reschedule_url must be a single http(s) URL")
    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.fragment:
        raise VisitInputError("reschedule_url must be a single http(s) URL")
    return value


def _starts_at(value: object) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise VisitInputError("starts_at is required")
    raw = value.strip()
    if raw.endswith(("Z", "z")):
        raw = f"{raw[:-1]}+00:00"
    try:
        moment = datetime.fromisoformat(raw)
    except ValueError:
        raise VisitInputError("starts_at must be an ISO 8601 timestamp") from None
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise VisitInputError("starts_at must include a UTC offset")
    return moment.astimezone(IST)


def parse_visit(params: dict) -> VisitMessage:
    """Validate the visit fields shared by every visit-message tool."""
    if not isinstance(params, dict):
        raise VisitInputError("params must be an object")
    return VisitMessage(
        lead_name=_text(params, "lead_name", 120),
        property_name=_text(params, "property_name", 160),
        starts_at=_starts_at(params.get("starts_at")),
        agent_name=_text(params, "agent_name", 120),
        reschedule_url=_reschedule_url(params.get("reschedule_url")),
    )


def parse_email(params: dict, field: str) -> str:
    """One plain address from the visit fields, trimmed."""
    value = params.get(field)
    if not isinstance(value, str) or not _EMAIL.fullmatch(value.strip()):
        raise VisitInputError(f"{field} must be a single email address")
    return value.strip()


def format_visit_time(moment: datetime) -> str:
    """Format an aware timestamp as ``Sat 03 Jan 2026, 11:00 AM IST``.

    Weekday and month names come from fixed tables so the output never
    depends on the server's locale.
    """
    local = moment.astimezone(IST)
    hour = local.hour % 12 or 12
    meridiem = "AM" if local.hour < 12 else "PM"
    return (
        f"{_WEEKDAYS[local.weekday()]} {local.day:02d} "
        f"{_MONTHS[local.month - 1]} {local.year}, "
        f"{hour}:{local.minute:02d} {meridiem} IST"
    )


def whatsapp_body_parameters(visit: VisitMessage) -> list[str]:
    """Ordered template body values, matching ``PARAMETER_ORDER``."""
    return [
        visit.lead_name,
        visit.property_name,
        visit.visit_time,
        visit.agent_name,
        visit.reschedule_url,
    ]


def _check_kind(kind: object) -> str:
    if kind not in VISIT_KINDS:
        raise VisitInputError("kind must be one of: " + ", ".join(VISIT_KINDS))
    return str(kind)


_SUBJECTS = {
    "confirmation": "Aapki site visit confirm hai - {property}",
    "reminder": "Reminder: aapki site visit - {property}",
    "no_show_recovery": "Visit miss ho gayi - naya time chunein ({property})",
}

_LINES = {
    "confirmation": (
        "{property} ki aapki site visit confirm ho gayi hai.",
        "Kab: {when}",
        "Aapke host: {agent}",
        "Time badalna ho to yahan se naya slot chun lein: {url}",
    ),
    "reminder": (
        "Reminder: {property} ki aapki site visit {when} ko hai.",
        "Aapke host: {agent}",
        "Aane mein dikkat ho to yahan se naya time chun lein: {url}",
    ),
    "no_show_recovery": (
        "Aap {when} ki {property} site visit par nahi aa paaye.",
        "Koi baat nahi - apne hisaab se naya time chun lein: {url}",
        "Aapke host: {agent}",
    ),
}


def email_content(kind: str, visit: VisitMessage) -> tuple[str, str, str]:
    """Return ``(subject, text, html)`` for one visit message.

    Every substituted value is escaped for HTML, so a lead name or property
    title can never inject markup into the email.
    """
    kind = _check_kind(kind)
    values = {
        "property": visit.property_name,
        "when": visit.visit_time,
        "agent": visit.agent_name,
        "url": visit.reschedule_url,
    }
    rendered = [line.format(**values) for line in _LINES[kind]]
    subject = _SUBJECTS[kind].format(**values)
    greeting = f"Namaste {visit.lead_name},"
    text = "\n\n".join([greeting, "\n".join(rendered)])
    link = escape(visit.reschedule_url, quote=True)
    paragraphs = []
    for template, line in zip(_LINES[kind], rendered):
        safe = escape(line, quote=True)
        if "{url}" in template:
            safe = safe.replace(link, f'<a href="{link}">{link}</a>', 1)
        paragraphs.append(f"<p>{safe}</p>")
    html = "<div>" + f"<p>{escape(greeting, quote=True)}</p>" + "".join(paragraphs) + "</div>"
    return subject, text, html
