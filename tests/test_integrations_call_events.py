"""Call-status webhooks mapped onto the canonical call event.

Both calling providers retry a callback, so the adapter has to verify the
delivery over its raw bytes, map the provider's own fields onto one event, and
make a repeat land on the same event instead of a second one.
"""

import hashlib
import hmac
import json
from datetime import datetime, timezone
from urllib.parse import urlencode

import pytest

from app.integrations.adapters.base import IntegrationError, NotConfigured
from app.integrations.webhook_security import ReplayGuard

_VAPI_SECRET = "fake-vapi-webhook"
_EXOTEL_SECRET = "fake-exotel-webhook"
_VAPI_CALL = "7c9e6679-7425-40de-944b-e07fc1f90ae7"
_EXOTEL_SID = "80bfbec2d78bbbf10fb851f4fa165211"


def _vapi(monkeypatch, *, secret=_VAPI_SECRET):
    from app.integrations.adapters import vapi

    monkeypatch.setenv("VAPI_API_KEY", "fake-vapi")
    if secret is None:
        monkeypatch.delenv("VAPI_WEBHOOK_SECRET", raising=False)
    else:
        monkeypatch.setenv("VAPI_WEBHOOK_SECRET", secret)
    monkeypatch.setattr(vapi.ADAPTER, "_replay_guard", ReplayGuard(), raising=False)
    return vapi.ADAPTER


def _exotel(monkeypatch, *, secret=_EXOTEL_SECRET):
    from app.integrations.adapters import exotel

    for name, value in {
        "EXOTEL_ACCOUNT_SID": "acct",
        "EXOTEL_API_KEY": "fake-key",
        "EXOTEL_API_TOKEN": "fake-token",
        "EXOTEL_REGION": "singapore",
    }.items():
        monkeypatch.setenv(name, value)
    if secret is None:
        monkeypatch.delenv("EXOTEL_WEBHOOK_SECRET", raising=False)
    else:
        monkeypatch.setenv("EXOTEL_WEBHOOK_SECRET", secret)
    monkeypatch.setattr(exotel.ADAPTER, "_replay_guard", ReplayGuard(), raising=False)
    return exotel.ADAPTER


def _vapi_headers(secret=_VAPI_SECRET):
    return {"X-Vapi-Secret": secret}


def _exotel_headers(body: str, secret=_EXOTEL_SECRET):
    digest = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
    return {"X-Exotel-Signature": digest}


def _vapi_report(**overrides):
    payload = {
        "message": {
            "type": "end-of-call-report",
            "timestamp": 1795127474240,
            "endedReason": "customer-ended-call",
            "startedAt": "2026-11-19T22:30:50.903Z",
            "endedAt": "2026-11-19T22:31:11.254Z",
            "cost": 0.019,
            "artifact": {
                "recordingUrl": "https://storage.example.test/rec.mp3",
                "structuredOutputs": {
                    "00000000-0000-4000-8000-000000000002": {
                        "name": "caller_intent",
                        "result": "Wants a 2BHK site visit",
                    }
                },
            },
            "analysis": {"summary": "Buyer asked for an Andheri site visit."},
            "call": {
                "id": _VAPI_CALL,
                "type": "outboundPhoneCall",
                "status": "ended",
                "name": "lead-4821",
                "metadata": {"lead_id": "lead-4821", "crm_deal_id": "deal-77"},
            },
            "customer": {"number": "+919876543210", "name": "Ravi"},
            "phoneNumber": {"number": "+912266001100"},
        }
    }
    payload["message"].update(overrides)
    return payload


def _exotel_fields(**overrides):
    fields = {
        "CallSid": _EXOTEL_SID,
        "DateUpdated": "2024-01-15 14:30:45",
        "Status": "completed",
        "RecordingUrl": "https://s3.example.test/recordings/abc123.mp3",
        "EventType": "terminal",
        "DateCreated": "2024-01-15 14:25:10",
        "To": "09123456789",
        "From": "09876543210",
        "PhoneNumberSid": "0XXXXXX4890",
        "StartTime": "2024-01-15 14:25:12",
        "EndTime": "2024-01-15 14:30:45",
        "ConversationDuration": 320,
        "Direction": "outbound-api",
        "CustomField": "lead-4821",
        "Legs": json.dumps(
            [
                {"OnCallDuration": 335, "Status": "completed", "AnsweredBy": "NA"},
                {"OnCallDuration": 320, "Status": "completed", "AnsweredBy": "HUMAN"},
            ]
        ),
    }
    fields.update(overrides)
    return fields


def test_vapi_end_of_call_report_becomes_one_call_event(monkeypatch):
    adapter = _vapi(monkeypatch)
    body = json.dumps(_vapi_report())
    result = adapter.execute(
        "vapi_call_event", {"body": body, "headers": _vapi_headers()}
    )
    event = result.raw
    assert result.reference == event["event_key"]
    assert event["provider"] == "vapi"
    assert event["event_type"] == "call.report"
    assert event["duplicate"] is False
    assert len(event["event_key"]) == 64
    call = event["call"]
    assert call["id"] == _VAPI_CALL
    assert call["status"] == "ended"
    assert call["disposition"] == "connected"
    assert call["direction"] == "outbound"
    assert call["duration_seconds"] == 21
    assert call["started_at"] == "2026-11-19T22:30:50Z"
    assert call["ended_at"] == "2026-11-19T22:31:11Z"
    assert call["recording_url"] == "https://storage.example.test/rec.mp3"
    assert call["cost"] == 0.019
    assert call["ended_reason"] == "customer-ended-call"
    assert call["summary"] == "Buyer asked for an Andheri site visit."
    assert call["structured_outputs"] == {
        "caller_intent": "Wants a 2BHK site visit"
    }
    assert call["metadata"]["crm_deal_id"] == "deal-77"
    assert call["reference"] == "lead-4821"
    assert event["lead"] == {
        "phone": "+919876543210",
        "name": "Ravi",
        "external_id": "lead-4821",
    }
    assert event["crm"]["activity"] == "call"
    assert event["crm"]["outcome"] == "connected"
    assert event["crm"]["suggested_lead_status"] == "contacted"
    assert event["crm"]["duration_seconds"] == 21
    assert event["crm"]["event_key"] == event["event_key"]
    expected = datetime.fromtimestamp(1795127474.24, timezone.utc)
    assert event["occurred_at"] == expected.replace(microsecond=0).isoformat().replace(
        "+00:00", "Z"
    )


def test_vapi_status_update_before_the_call_connects(monkeypatch):
    adapter = _vapi(monkeypatch)
    body = json.dumps(
        {
            "message": {
                "type": "status-update",
                "status": "ringing",
                "call": {"id": _VAPI_CALL, "type": "outboundPhoneCall"},
            }
        }
    )
    event = adapter.execute(
        "vapi_call_event", {"body": body, "headers": _vapi_headers()}
    ).raw
    assert event["event_type"] == "call.status"
    assert event["call"]["status"] == "ringing"
    assert event["call"]["disposition"] == "in_progress"
    assert event["crm"]["suggested_lead_status"] is None


@pytest.mark.parametrize(
    ("reason", "disposition", "status"),
    [
        ("customer-did-not-answer", "no_answer", "attempted"),
        ("customer-busy", "busy", "attempted"),
        ("voicemail", "voicemail", "attempted"),
        ("assistant-error", "failed", "unreachable"),
        ("pipeline-error-deepgram-transcriber-failed", "failed", "unreachable"),
        ("silence-timed-out", "connected", "contacted"),
    ],
)
def test_vapi_ended_reasons_set_the_disposition(monkeypatch, reason, disposition, status):
    adapter = _vapi(monkeypatch)
    body = json.dumps(_vapi_report(endedReason=reason))
    event = adapter.execute(
        "vapi_call_event", {"body": body, "headers": _vapi_headers()}
    ).raw
    assert event["call"]["disposition"] == disposition
    assert event["crm"]["outcome"] == disposition
    assert event["crm"]["suggested_lead_status"] == status


def test_vapi_report_for_a_call_that_never_connected(monkeypatch):
    adapter = _vapi(monkeypatch)
    report = _vapi_report(endedReason="customer-did-not-answer", artifact={})
    report["message"].pop("startedAt")
    report["message"].pop("endedAt")
    event = adapter.execute(
        "vapi_call_event", {"body": json.dumps(report), "headers": _vapi_headers()}
    ).raw
    assert event["call"]["disposition"] == "no_answer"
    assert event["call"]["duration_seconds"] is None
    assert event["call"]["recording_url"] is None
    assert event["call"]["structured_outputs"] == {}


def test_vapi_rejects_an_unsupported_server_message(monkeypatch):
    adapter = _vapi(monkeypatch)
    body = json.dumps({"message": {"type": "transcript", "call": {"id": _VAPI_CALL}}})
    with pytest.raises(IntegrationError, match="unsupported event type"):
        adapter.execute("vapi_call_event", {"body": body, "headers": _vapi_headers()})


def test_vapi_requires_a_configured_webhook_secret(monkeypatch):
    adapter = _vapi(monkeypatch, secret=None)
    with pytest.raises(NotConfigured, match="vapi"):
        adapter.execute(
            "vapi_call_event",
            {"body": json.dumps(_vapi_report()), "headers": _vapi_headers()},
        )


@pytest.mark.parametrize(
    ("headers", "reason"),
    [
        ({}, "missing_secret"),
        ({"X-Vapi-Secret": "wrong"}, "bad_secret_token"),
    ],
)
def test_vapi_rejects_an_unverified_delivery(monkeypatch, headers, reason):
    adapter = _vapi(monkeypatch)
    with pytest.raises(IntegrationError, match=f"webhook rejected \\({reason}\\)"):
        adapter.execute(
            "vapi_call_event",
            {"body": json.dumps(_vapi_report()), "headers": headers},
        )


def test_vapi_custom_hmac_credential_is_verified(monkeypatch):
    adapter = _vapi(monkeypatch)
    body = json.dumps(_vapi_report())
    moment = int(datetime.now(timezone.utc).timestamp())
    digest = hmac.new(
        _VAPI_SECRET.encode(), f"{moment}.".encode() + body.encode(), hashlib.sha256
    ).hexdigest()
    event = adapter.execute(
        "vapi_call_event",
        {
            "body": body,
            "headers": {"x-signature": digest, "x-timestamp": str(moment)},
        },
    ).raw
    assert event["call"]["id"] == _VAPI_CALL
    stale = moment - 3600
    stale_digest = hmac.new(
        _VAPI_SECRET.encode(), f"{stale}.".encode() + body.encode(), hashlib.sha256
    ).hexdigest()
    with pytest.raises(IntegrationError, match="webhook rejected \\(stale_timestamp\\)"):
        adapter.execute(
            "vapi_call_event",
            {
                "body": body,
                "headers": {"x-signature": stale_digest, "x-timestamp": str(stale)},
            },
        )


def test_a_retried_vapi_delivery_is_acknowledged_as_a_duplicate(monkeypatch):
    adapter = _vapi(monkeypatch)
    body = json.dumps(_vapi_report())
    first = adapter.execute(
        "vapi_call_event", {"body": body, "headers": _vapi_headers()}
    ).raw
    second = adapter.execute(
        "vapi_call_event", {"body": body, "headers": _vapi_headers()}
    ).raw
    assert first["duplicate"] is False
    assert second["duplicate"] is True
    assert second["event_key"] == first["event_key"]
    assert second["call"] == first["call"]


def test_exotel_form_callback_becomes_one_call_event(monkeypatch):
    adapter = _exotel(monkeypatch)
    body = urlencode(_exotel_fields())
    result = adapter.execute(
        "exotel_call_event", {"body": body, "headers": _exotel_headers(body)}
    )
    event = result.raw
    assert result.reference == event["event_key"]
    assert event["provider"] == "exotel"
    assert event["event_type"] == "call.status"
    call = event["call"]
    assert call["id"] == _EXOTEL_SID
    assert call["status"] == "completed"
    assert call["disposition"] == "connected"
    assert call["direction"] == "outbound"
    assert call["duration_seconds"] == 320
    assert call["started_at"] == "2024-01-15T14:25:12"
    assert call["ended_at"] == "2024-01-15T14:30:45"
    assert call["recording_url"] == "https://s3.example.test/recordings/abc123.mp3"
    assert call["answered_by"] == "HUMAN"
    assert call["legs"][1] == {
        "status": "completed",
        "duration_seconds": 320,
        "answered_by": "HUMAN",
    }
    assert call["reference"] == "lead-4821"
    assert call["cost"] is None
    assert event["lead"] == {
        "phone": "+919123456789",
        "name": None,
        "external_id": "lead-4821",
    }
    assert event["crm"]["outcome"] == "connected"
    assert event["crm"]["suggested_lead_status"] == "contacted"


def test_exotel_json_callback_and_answered_event(monkeypatch):
    adapter = _exotel(monkeypatch)
    body = json.dumps(
        _exotel_fields(EventType="answered", Status="in-progress", Legs=[])
    )
    event = adapter.execute(
        "exotel_call_event",
        {"body": body, "headers": _exotel_headers(body), "content_type": "json"},
    ).raw
    assert event["event_type"] == "call.answered"
    assert event["call"]["disposition"] == "connected"


@pytest.mark.parametrize(
    ("status", "answered_by", "duration", "disposition", "suggested"),
    [
        ("no-answer", "NA", 0, "no_answer", "attempted"),
        ("busy", "NA", 0, "busy", "attempted"),
        ("failed", "NA", 0, "failed", "unreachable"),
        ("canceled", "NA", 0, "failed", "unreachable"),
        ("completed", "Machine", 12, "voicemail", "attempted"),
        ("completed", "NotSure", 0, "no_answer", "attempted"),
    ],
)
def test_exotel_statuses_set_the_disposition(
    monkeypatch, status, answered_by, duration, disposition, suggested
):
    adapter = _exotel(monkeypatch)
    body = urlencode(
        _exotel_fields(
            Status=status,
            ConversationDuration=duration,
            Legs=json.dumps([{"OnCallDuration": 0, "Status": status, "AnsweredBy": answered_by}]),
        )
    )
    event = adapter.execute(
        "exotel_call_event", {"body": body, "headers": _exotel_headers(body)}
    ).raw
    assert event["call"]["disposition"] == disposition
    assert event["crm"]["suggested_lead_status"] == suggested


def test_exotel_inbound_call_reads_the_caller_as_the_lead(monkeypatch):
    adapter = _exotel(monkeypatch)
    body = urlencode(_exotel_fields(Direction="inbound", From="09876543210", To="0XXXXXX4890"))
    event = adapter.execute(
        "exotel_call_event", {"body": body, "headers": _exotel_headers(body)}
    ).raw
    assert event["call"]["direction"] == "inbound"
    assert event["lead"]["phone"] == "+919876543210"


def test_exotel_rejects_a_delivery_without_a_call_sid(monkeypatch):
    adapter = _exotel(monkeypatch)
    body = urlencode({"Status": "completed"})
    with pytest.raises(IntegrationError, match="payload has no CallSid"):
        adapter.execute(
            "exotel_call_event", {"body": body, "headers": _exotel_headers(body)}
        )


def test_exotel_rejects_a_delivery_without_a_valid_signature(monkeypatch):
    adapter = _exotel(monkeypatch)
    body = urlencode(_exotel_fields())
    with pytest.raises(IntegrationError, match="webhook rejected \\(missing_signature\\)"):
        adapter.execute("exotel_call_event", {"body": body})
    with pytest.raises(IntegrationError, match="webhook rejected \\(bad_signature\\)"):
        adapter.execute(
            "exotel_call_event",
            {"body": body, "headers": {"X-Exotel-Signature": "0" * 64}},
        )


def test_exotel_requires_a_configured_webhook_secret(monkeypatch):
    adapter = _exotel(monkeypatch, secret=None)
    body = urlencode(_exotel_fields())
    with pytest.raises(NotConfigured, match="exotel"):
        adapter.execute(
            "exotel_call_event", {"body": body, "headers": _exotel_headers(body)}
        )


def test_received_at_must_carry_a_zone_and_overrides_the_payload(monkeypatch):
    adapter = _vapi(monkeypatch)
    body = json.dumps(_vapi_report())
    event = adapter.execute(
        "vapi_call_event",
        {
            "body": body,
            "headers": _vapi_headers(),
            "received_at": "2026-12-31T10:00:00+05:30",
        },
    ).raw
    assert event["occurred_at"] == "2026-12-31T04:30:00Z"
    with pytest.raises(IntegrationError, match="received_at"):
        adapter.execute(
            "vapi_call_event",
            {"body": body, "headers": _vapi_headers(), "received_at": "yesterday"},
        )


def test_event_keys_are_stable_per_event_and_differ_by_status(monkeypatch):
    adapter = _vapi(monkeypatch)
    ringing = adapter.execute(
        "vapi_call_event",
        {
            "body": json.dumps(
                {
                    "message": {
                        "type": "status-update",
                        "status": "ringing",
                        "call": {"id": _VAPI_CALL},
                    }
                }
            ),
            "headers": _vapi_headers(),
        },
    ).raw
    answered = adapter.execute(
        "vapi_call_event",
        {
            "body": json.dumps(
                {
                    "message": {
                        "type": "status-update",
                        "status": "in-progress",
                        "call": {"id": _VAPI_CALL},
                    }
                }
            ),
            "headers": _vapi_headers(),
        },
    ).raw
    assert ringing["event_key"] != answered["event_key"]
    assert answered["call"]["disposition"] == "connected"


def test_headers_must_be_a_name_to_value_object(monkeypatch):
    adapter = _vapi(monkeypatch)
    body = json.dumps(_vapi_report())
    with pytest.raises(IntegrationError, match="headers must be an object"):
        adapter.execute("vapi_call_event", {"body": body, "headers": ["X-Vapi-Secret"]})
    with pytest.raises(IntegrationError, match="headers must map names to values"):
        adapter.execute(
            "vapi_call_event", {"body": body, "headers": {"X-Vapi-Secret": {"a": 1}}}
        )
