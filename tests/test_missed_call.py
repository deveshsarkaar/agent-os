import pytest

from app.workflows.missed_call import draft_reply, needs_human, validate_missed_call


def test_valid_call_is_cleaned():
    clean = validate_missed_call({"phone": "+91 98110 12345", "name": "Rohit",
                                  "interest": "3BHK Sector 150", "ring_seconds": 18})
    assert clean["name"] == "Rohit"
    assert clean["ring_seconds"] == 18


def test_short_number_rejected():
    with pytest.raises(ValueError):
        validate_missed_call({"phone": "12345"})


def test_consent_withdrawn_rejected():
    with pytest.raises(ValueError):
        validate_missed_call({"phone": "9811012345", "consent": False})


def test_draft_has_two_slots_and_no_price():
    text = draft_reply({"phone": "9811012345", "interest": "2BHK"})
    assert "kal 11 baje" in text and "kal 5 baje" in text
    assert "price" not in text.lower()
    assert "Namaste" in text


def test_legal_words_go_to_human():
    assert needs_human({"message": "I will go to court"}) is True
    assert needs_human({"message": "need a 2bhk"}) is False
