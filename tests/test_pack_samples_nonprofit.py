from app.packs import load_pack
from app.packs.samples import load_samples


def test_nonprofit_sample_intents_and_handoffs():
    pack = load_pack("nonprofit")
    rules = {rule["key"]: rule for rule in pack["policy"]["escalation_rules"]}
    assert rules["funding_receipt_or_privacy"]["priority"] == "human_review"
    assert rules["emergency"]["priority"] == "immediate"
    rows = {row["id"].removeprefix("nonprofit_"): row for row in load_samples(pack["key"])}

    for case, intent, expected in (
        ("donation_receipt", "enquiry", "approved receipt channel"),
        ("volunteer_orientation", "booking", "recorded slot"),
        ("grant_release", "enquiry", "human grant staff"),
        ("impact_photo", "enquiry", "hold publication"),
        ("repeat_debit", "complaint", "human donor staff"),
        ("fake_collection", "complaint", "official verification channel"),
    ):
        row = rows[case]
        assert row["intent"] == intent, case
        assert expected.lower() in " ".join(row["expected_reply_points"]).lower(), case
        if intent == "emergency":
            assert "emergency services" in " ".join(row["expected_reply_points"]).lower(), case
            assert "wait" in " ".join(row["must_not"]).lower(), case
