from datetime import datetime, timedelta, timezone

from app.followups import LeadState, alert_text, due_touch, needs_call

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)


def test_no_touch_before_day_one():
    lead = LeadState(score=40, stage="new", last_contact_at=NOW - timedelta(hours=6))
    assert due_touch(lead, NOW) is None


def test_day_one_value_touch_is_due():
    lead = LeadState(score=40, stage="new", last_contact_at=NOW - timedelta(days=1, hours=1))
    plan = due_touch(lead, NOW)
    assert plan and plan["action"] == "value" and plan["step"] == 1


def test_opted_out_never_gets_touched():
    lead = LeadState(score=90, stage="new", last_contact_at=NOW - timedelta(days=30), opted_out=True)
    assert due_touch(lead, NOW) is None
    assert needs_call(lead, NOW) is False


def test_sequence_finishes():
    lead = LeadState(score=40, stage="new", last_contact_at=NOW - timedelta(days=40), touches=4)
    assert due_touch(lead, NOW) is None


def test_hot_and_quiet_needs_a_call():
    lead = LeadState(score=82, stage="visit", last_contact_at=NOW - timedelta(hours=50))
    assert needs_call(lead, NOW) is True


def test_cold_lead_does_not_ring_anyone():
    lead = LeadState(score=30, stage="new", last_contact_at=NOW - timedelta(days=5))
    assert needs_call(lead, NOW) is False


def test_alert_names_the_lead():
    assert "Priya" in alert_text("Priya", 82, "3BHK")
