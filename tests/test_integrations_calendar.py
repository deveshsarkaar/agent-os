"""Google Calendar visit scheduling: request contracts, slot maths and refusals.

Provider traffic is mocked through the transport; nothing contacts Google.
"""

import json
import logging

import httpx
import pytest

from app.integrations.adapters.base import IntegrationError, NotConfigured
from app.integrations.adapters.google_calendar import ADAPTER as CALENDAR

TOKEN = "fake-google-access-token"
EVENT_ID = "abc123visit"
EVENT = {
    "summary": "Site visit - Palm Grove 3BHK",
    "starts_at": "2027-01-04T11:00:00+05:30",
    "ends_at": "2027-01-04T11:45:00+05:30",
    "attendee_email": "asha@example.org",
    "location": "Palm Grove, Sector 45",
    "description": "3BHK visit with Ravi",
    "reminder_minutes": [1440, 60],
}
FREEBUSY = {
    "kind": "calendar#freeBusy",
    "calendars": {"primary": {"busy": [
        {"start": "2027-01-04T04:00:00Z", "end": "2027-01-04T05:00:00Z"},
    ]}},
}


@pytest.fixture(autouse=True)
def calendar_env(monkeypatch):
    for name in ("GOOGLE_CALENDAR_ACCESS_TOKEN", "GOOGLE_CALENDAR_ID",
                 "GOOGLE_CALENDAR_TIME_ZONE"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def fake_http(monkeypatch):
    requests = []
    responses = []

    def handle_request(self, request):
        requests.append(request)
        assert responses, "Unexpected provider HTTP request"
        return responses.pop(0)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle_request)
    return requests, responses


def configure(monkeypatch, **extra):
    monkeypatch.setenv("GOOGLE_CALENDAR_ACCESS_TOKEN", TOKEN)
    for name, value in extra.items():
        monkeypatch.setenv(name, value)
    assert CALENDAR.configured()


def test_tools_and_unconfigured_behaviour(fake_http):
    requests, _ = fake_http
    names = {tool["name"] for tool in CALENDAR.tools()}
    assert names == {
        "google_calendar_list_visit_events",
        "google_calendar_find_visit_slots",
        "google_calendar_create_visit_event",
        "google_calendar_update_visit_event",
        "google_calendar_cancel_visit_event",
    }
    assert CALENDAR.department == "sales"
    assert not CALENDAR.configured()
    for tool in CALENDAR.tools():
        assert tool["name"].startswith("google_calendar_") and tool["description"]
        assert tool["input_schema"]["type"] == "object"
        with pytest.raises(NotConfigured, match="google_calendar: not configured"):
            CALENDAR.execute(tool["name"], {})
    assert requests == []


def test_find_visit_slots_queries_freebusy_and_skips_busy_blocks(monkeypatch, fake_http, caplog):
    requests, responses = fake_http
    configure(monkeypatch)
    responses.append(httpx.Response(200, json=FREEBUSY))
    with caplog.at_level(logging.DEBUG):
        result = CALENDAR.execute("google_calendar_find_visit_slots", {
            "time_min": "2027-01-04T09:00:00+05:30",
            "time_max": "2027-01-04T12:00:00+05:30",
            "slot_minutes": 30,
        })
    (request,) = requests
    assert request.method == "POST"
    assert str(request.url) == "https://www.googleapis.com/calendar/v3/freeBusy"
    assert request.headers["authorization"] == f"Bearer {TOKEN}"
    assert json.loads(request.content) == {
        "timeMin": "2027-01-04T09:00:00+05:30",
        "timeMax": "2027-01-04T12:00:00+05:30",
        "timeZone": "Asia/Kolkata",
        "items": [{"id": "primary"}],
    }
    # 09:30-10:30 IST is busy, so only the four free half hours come back.
    assert result.raw["slots"] == [
        "2027-01-04T09:00:00+05:30",
        "2027-01-04T10:30:00+05:30",
        "2027-01-04T11:00:00+05:30",
        "2027-01-04T11:30:00+05:30",
    ]
    assert result.raw["busy"] == [
        {"start": "2027-01-04T04:00:00+00:00", "end": "2027-01-04T05:00:00+00:00"},
    ]
    assert result.reference == ""
    assert TOKEN not in caplog.text


def test_find_visit_slots_respects_max_slots_and_configured_calendar(monkeypatch, fake_http):
    requests, responses = fake_http
    configure(monkeypatch, GOOGLE_CALENDAR_ID="visits@propvance.example")
    responses.append(httpx.Response(200, json={"calendars": {"visits@propvance.example": {"busy": []}}}))
    result = CALENDAR.execute("google_calendar_find_visit_slots", {
        "time_min": "2027-01-04T09:00:00+05:30",
        "time_max": "2027-01-04T12:00:00+05:30",
        "max_slots": 2,
    })
    (request,) = requests
    assert json.loads(request.content)["items"] == [{"id": "visits@propvance.example"}]
    assert len(result.raw["slots"]) == 2


@pytest.mark.parametrize("entry,message", [
    ({"errors": [{"domain": "global", "reason": "notFound"}]}, "calendar access refused"),
    ({"busy": [{"start": "not-a-time", "end": "2027-01-04T05:00:00Z"}]}, "malformed busy interval"),
    ({"busy": [{"start": "2027-01-04T04:00:00", "end": "2027-01-04T05:00:00"}]}, "malformed busy interval"),
])
def test_find_visit_slots_refuses_unusable_provider_answers(
    monkeypatch, fake_http, entry, message,
):
    requests, responses = fake_http
    configure(monkeypatch)
    responses.append(httpx.Response(200, json={"calendars": {"primary": entry}}))
    with pytest.raises(IntegrationError, match=message):
        CALENDAR.execute("google_calendar_find_visit_slots", {
            "time_min": "2027-01-04T09:00:00+05:30",
            "time_max": "2027-01-04T12:00:00+05:30",
        })
    assert len(requests) == 1


def test_find_visit_slots_requires_an_ordered_aware_window(monkeypatch, fake_http):
    requests, _ = fake_http
    configure(monkeypatch)
    for params in (
        {"time_min": "2027-01-04T09:00:00", "time_max": "2027-01-04T12:00:00+05:30"},
        {"time_min": "2027-01-04T12:00:00+05:30", "time_max": "2027-01-04T09:00:00+05:30"},
        {"time_min": "2027-01-04T09:00:00+05:30", "time_max": "2027-01-04T12:00:00+05:30",
         "slot_minutes": 1},
    ):
        with pytest.raises(IntegrationError, match="invalid input for google_calendar_find_visit_slots"):
            CALENDAR.execute("google_calendar_find_visit_slots", params)
    assert requests == []


def test_create_visit_event_prepares_documented_request(monkeypatch, fake_http, caplog):
    requests, responses = fake_http
    configure(monkeypatch)
    responses.append(httpx.Response(200, json={"id": "evt_01", "status": "confirmed"}))
    with caplog.at_level(logging.DEBUG):
        result = CALENDAR.execute("google_calendar_create_visit_event", EVENT)
    (request,) = requests
    assert request.method == "POST"
    assert str(request.url) == "https://www.googleapis.com/calendar/v3/calendars/primary/events?sendUpdates=all"
    assert request.headers["authorization"] == f"Bearer {TOKEN}"
    assert json.loads(request.content) == {
        "summary": EVENT["summary"],
        "start": {"dateTime": EVENT["starts_at"], "timeZone": "Asia/Kolkata"},
        "end": {"dateTime": EVENT["ends_at"], "timeZone": "Asia/Kolkata"},
        "attendees": [{"email": EVENT["attendee_email"]}],
        "location": EVENT["location"],
        "description": EVENT["description"],
        "reminders": {"useDefault": False, "overrides": [
            {"method": "popup", "minutes": 1440},
            {"method": "popup", "minutes": 60},
        ]},
    }
    assert result.reference == "evt_01" and result.raw["status"] == "confirmed"
    assert TOKEN not in caplog.text


def test_create_visit_event_without_reminders_or_location(monkeypatch, fake_http):
    requests, responses = fake_http
    configure(monkeypatch, GOOGLE_CALENDAR_TIME_ZONE="Asia/Dubai")
    responses.append(httpx.Response(200, json={"id": "evt_02"}))
    CALENDAR.execute("google_calendar_create_visit_event", {
        "summary": "Visit", "starts_at": EVENT["starts_at"], "ends_at": EVENT["ends_at"],
        "attendee_email": EVENT["attendee_email"], "send_updates": "none",
    })
    (request,) = requests
    body = json.loads(request.content)
    assert "reminders" not in body and "location" not in body
    assert body["start"]["timeZone"] == "Asia/Dubai"
    assert "sendUpdates=none" in str(request.url)


@pytest.mark.parametrize("overrides", [
    {"attendee_email": "not-an-email"},
    {"ends_at": "2027-01-04T10:00:00+05:30"},
    {"starts_at": "2027-01-04T11:00:00"},
    {"reminder_minutes": [1, 2, 3, 4, 5, 6]},
    {"send_updates": "everyone"},
    {"event_id": "NotBase32Hex"},
    {"event_id": "abc"},
])
def test_create_visit_event_refuses_invalid_input_before_any_request(monkeypatch, fake_http, overrides):
    requests, _ = fake_http
    configure(monkeypatch)
    with pytest.raises(IntegrationError, match="invalid input for google_calendar_create_visit_event"):
        CALENDAR.execute("google_calendar_create_visit_event", {**EVENT, **overrides})
    assert requests == []


def test_update_visit_event_patches_only_supplied_fields(monkeypatch, fake_http):
    requests, responses = fake_http
    configure(monkeypatch)
    responses.append(httpx.Response(200, json={"id": EVENT_ID}))
    result = CALENDAR.execute("google_calendar_update_visit_event", {
        "event_id": EVENT_ID,
        "starts_at": "2027-01-05T15:00:00+05:30",
        "ends_at": "2027-01-05T15:45:00+05:30",
    })
    (request,) = requests
    assert request.method == "PATCH"
    assert str(request.url) == (
        f"https://www.googleapis.com/calendar/v3/calendars/primary/events/{EVENT_ID}"
        "?sendUpdates=all"
    )
    assert json.loads(request.content) == {
        "start": {"dateTime": "2027-01-05T15:00:00+05:30", "timeZone": "Asia/Kolkata"},
        "end": {"dateTime": "2027-01-05T15:45:00+05:30", "timeZone": "Asia/Kolkata"},
    }
    assert result.reference == EVENT_ID


@pytest.mark.parametrize("params", [
    {"event_id": EVENT_ID},
    {"event_id": "../contacts"},
    {"event_id": EVENT_ID, "summary": "x" * 301},
])
def test_update_visit_event_refuses_invalid_input_before_any_request(monkeypatch, fake_http, params):
    requests, _ = fake_http
    configure(monkeypatch)
    with pytest.raises(IntegrationError, match="invalid input for google_calendar_update_visit_event"):
        CALENDAR.execute("google_calendar_update_visit_event", params)
    assert requests == []


def test_cancel_visit_event_reports_the_supplied_id_on_204(monkeypatch, fake_http):
    requests, responses = fake_http
    configure(monkeypatch)
    responses.append(httpx.Response(204))
    result = CALENDAR.execute("google_calendar_cancel_visit_event", {"event_id": EVENT_ID})
    (request,) = requests
    assert request.method == "DELETE"
    assert str(request.url).endswith(f"/events/{EVENT_ID}?sendUpdates=all")
    assert result.reference == EVENT_ID
    assert result.raw == {"event_id": EVENT_ID, "status": "cancelled"}


def test_provider_error_is_sanitised(monkeypatch, fake_http, caplog):
    requests, responses = fake_http
    configure(monkeypatch)
    responses.append(httpx.Response(403, json={"error": {"message": "sensitive detail"}}))
    with caplog.at_level(logging.DEBUG), pytest.raises(IntegrationError, match="^google_calendar: HTTP 403$") as raised:
        CALENDAR.execute("google_calendar_create_visit_event", EVENT)
    assert "sensitive detail" not in str(raised.value) + caplog.text
    assert TOKEN not in caplog.text
    assert len(requests) == 1


@pytest.mark.parametrize("setting,value,message", [
    ("GOOGLE_CALENDAR_ID", "../../other", "invalid configured calendar ID"),
    ("GOOGLE_CALENDAR_ID", "a b@example.test", "invalid configured calendar ID"),
    ("GOOGLE_CALENDAR_TIME_ZONE", "Asia/", "invalid configured time zone"),
    ("GOOGLE_CALENDAR_TIME_ZONE", "../../etc/passwd", "invalid configured time zone"),
])
def test_unsafe_configuration_is_refused_before_any_request(
    monkeypatch, fake_http, setting, value, message,
):
    requests, _ = fake_http
    configure(monkeypatch)
    monkeypatch.setenv(setting, value)
    params = ({"event_id": EVENT_ID} if setting == "GOOGLE_CALENDAR_ID"
              else {"time_min": "2027-01-04T09:00:00+05:30",
                    "time_max": "2027-01-04T12:00:00+05:30"})
    action = ("google_calendar_cancel_visit_event" if setting == "GOOGLE_CALENDAR_ID"
              else "google_calendar_find_visit_slots")
    with pytest.raises(IntegrationError, match=message) as raised:
        CALENDAR.execute(action, params)
    assert value not in str(raised.value)
    assert requests == []


LISTING = {
    "kind": "calendar#events",
    "items": [
        {
            "id": "visit1abc",
            "status": "confirmed",
            "summary": "Site visit - Palm Grove 3BHK",
            "start": {"dateTime": "2027-01-04T11:00:00+05:30"},
            "end": {"dateTime": "2027-01-04T11:45:00+05:30"},
            "attendees": [{"email": "asha@example.org"}],
        },
        {
            "id": "cancelled1",
            "status": "cancelled",
            "start": {"dateTime": "2027-01-04T12:00:00+05:30"},
            "end": {"dateTime": "2027-01-04T12:30:00+05:30"},
        },
    ],
}


def test_list_visit_events_reads_the_window_and_skips_cancelled(monkeypatch, fake_http):
    requests, responses = fake_http
    configure(monkeypatch)
    responses.append(httpx.Response(200, json=LISTING))
    result = CALENDAR.execute("google_calendar_list_visit_events", {
        "time_min": "2027-01-04T00:00:00+05:30",
        "time_max": "2027-01-05T00:00:00+05:30",
        "query": "Palm Grove",
        "max_results": 5,
    })
    (request,) = requests
    assert request.method == "GET"
    assert str(request.url).split("?")[0] == (
        "https://www.googleapis.com/calendar/v3/calendars/primary/events"
    )
    assert request.headers["Authorization"] == f"Bearer {TOKEN}"
    params = request.url.params
    assert params["timeMin"] == "2027-01-04T00:00:00+05:30"
    assert params["timeMax"] == "2027-01-05T00:00:00+05:30"
    assert params["singleEvents"] == "true"
    assert params["orderBy"] == "startTime"
    assert params["maxResults"] == "5"
    assert params["q"] == "Palm Grove"
    assert result.reference == ""
    assert result.raw["events"] == [{
        "event_id": "visit1abc",
        "summary": "Site visit - Palm Grove 3BHK",
        "start": "2027-01-04T11:00:00+05:30",
        "end": "2027-01-04T11:45:00+05:30",
        "attendees": ["asha@example.org"],
    }]


def test_list_visit_events_refuses_a_bad_window_before_any_request(monkeypatch, fake_http):
    requests, _ = fake_http
    configure(monkeypatch)
    with pytest.raises(IntegrationError, match="invalid input for google_calendar_list_visit_events"):
        CALENDAR.execute("google_calendar_list_visit_events", {
            "time_min": "2027-01-05T00:00:00+05:30",
            "time_max": "2027-01-04T00:00:00+05:30",
        })
    assert requests == []


@pytest.mark.parametrize("body,message", [
    ({"items": "none"}, "response lacks the event list"),
    ({"items": [{"start": {"dateTime": "2027-01-04T11:00:00+05:30"}}]}, "response lacks an event ID"),
    ({"items": [{"id": "visit1abc", "start": {}, "end": {"dateTime": "2027-01-04T11:45:00+05:30"}}]},
     "malformed event start"),
])
def test_list_visit_events_refuses_a_malformed_answer(monkeypatch, fake_http, body, message):
    requests, responses = fake_http
    configure(monkeypatch)
    responses.append(httpx.Response(200, json=body))
    with pytest.raises(IntegrationError, match=message):
        CALENDAR.execute("google_calendar_list_visit_events", {
            "time_min": "2027-01-04T00:00:00+05:30",
            "time_max": "2027-01-05T00:00:00+05:30",
        })
    assert len(requests) == 1


def test_reschedule_by_start_keeps_the_visit_length(monkeypatch, fake_http):
    requests, responses = fake_http
    configure(monkeypatch)
    responses.append(httpx.Response(200, json={
        "start": {"dateTime": "2027-01-04T11:00:00+05:30"},
        "end": {"dateTime": "2027-01-04T11:45:00+05:30"},
    }))
    responses.append(httpx.Response(200, json={"id": EVENT_ID}))
    result = CALENDAR.execute("google_calendar_update_visit_event", {
        "event_id": EVENT_ID,
        "starts_at": "2027-01-06T16:00:00+05:30",
    })
    read, patch = requests
    assert read.method == "GET"
    assert read.url.path == f"/calendar/v3/calendars/primary/events/{EVENT_ID}"
    assert read.url.params["fields"] == "start,end"
    assert patch.method == "PATCH"
    assert json.loads(patch.content) == {
        "start": {"dateTime": "2027-01-06T16:00:00+05:30", "timeZone": "Asia/Kolkata"},
        "end": {"dateTime": "2027-01-06T16:45:00+05:30", "timeZone": "Asia/Kolkata"},
    }
    assert result.reference == EVENT_ID


def test_reschedule_by_end_keeps_the_visit_length(monkeypatch, fake_http):
    requests, responses = fake_http
    configure(monkeypatch)
    responses.append(httpx.Response(200, json={
        "start": {"dateTime": "2027-01-04T11:00:00+05:30"},
        "end": {"dateTime": "2027-01-04T11:45:00+05:30"},
    }))
    responses.append(httpx.Response(200, json={"id": EVENT_ID}))
    CALENDAR.execute("google_calendar_update_visit_event", {
        "event_id": EVENT_ID,
        "ends_at": "2027-01-07T10:00:00+05:30",
    })
    read, patch = requests
    assert read.method == "GET"
    assert json.loads(patch.content) == {
        "start": {"dateTime": "2027-01-07T09:15:00+05:30", "timeZone": "Asia/Kolkata"},
        "end": {"dateTime": "2027-01-07T10:00:00+05:30", "timeZone": "Asia/Kolkata"},
    }


def test_reschedule_refuses_an_all_day_event(monkeypatch, fake_http):
    requests, responses = fake_http
    configure(monkeypatch)
    responses.append(httpx.Response(200, json={
        "start": {"date": "2027-01-04"},
        "end": {"date": "2027-01-05"},
    }))
    with pytest.raises(IntegrationError, match="only a timed event can be moved"):
        CALENDAR.execute("google_calendar_update_visit_event", {
            "event_id": EVENT_ID,
            "starts_at": "2027-01-06T16:00:00+05:30",
        })
    assert len(requests) == 1


def test_create_visit_event_sends_a_client_chosen_id(monkeypatch, fake_http):
    requests, responses = fake_http
    configure(monkeypatch)
    responses.append(httpx.Response(200, json={"id": "visit42abc"}))
    result = CALENDAR.execute("google_calendar_create_visit_event", {**EVENT, "event_id": "visit42abc"})
    (request,) = requests
    assert json.loads(request.content)["id"] == "visit42abc"
    assert result.reference == "visit42abc"
