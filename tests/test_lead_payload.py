import pytest

from app.workflows.lead_response import (
    STEPS, decision_request, draft_prompt, needs_human, validate_payload,
)


def test_steps_are_ordered():
    assert STEPS == ["validate", "decide", "reply", "qualify", "book", "notify_human"]


def test_validate_requires_phone_and_message():
    with pytest.raises(ValueError):
        validate_payload({"source": "portal", "message": "3BHK"})
    with pytest.raises(ValueError):
        validate_payload({"phone": "9876543210", "source": "portal", "message": ""})


def test_validate_rejects_short_phone():
    with pytest.raises(ValueError):
        validate_payload({"phone": "12345", "source": "portal", "message": "3BHK chahiye"})


def test_validate_cleans_lead():
    lead = validate_payload({
        "phone": "+91 98765 43210", "source": "portal", "message": "3BHK Sector 150",
        "name": "  Priya  ", "city": "Noida",
    })
    assert lead["name"] == "Priya"
    assert lead["consent"] is True
    assert lead["phone"].startswith("+91")


def test_high_impact_language_goes_to_human():
    assert needs_human("Aap discount de sakte hain?")
    assert not needs_human("3BHK ka photo bhej dijiye")


def test_decision_request_shape():
    request = decision_request({"message": "3BHK chahiye"})
    assert request["decision_type"] == "lead.intent"
    assert request["questions"]["intent"]["type"] == "noul"


def test_prompt_mentions_lead_text():
    assert "3BHK" in draft_prompt({"message": "3BHK chahiye"})
