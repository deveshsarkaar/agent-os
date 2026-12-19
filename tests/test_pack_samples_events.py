from app.packs import load_pack
from app.packs.samples import load_samples


def test_events_sample_intents_and_handoffs():
    pack = load_pack("events")
    rules = {rule["key"]: rule for rule in pack["policy"]["escalation_rules"]}
    assert rules["vendor_or_client_commitment"]["priority"] == "human_review"
    assert rules["emergency"]["priority"] == "immediate"
    rows = {row["id"].removeprefix("events_"): row for row in load_samples(pack["key"])}

    for case, intent, expected in (
        ("wedding_brief", "enquiry", "indoor backup"),
        ("florist_hold", "booking", "authorized human staff"),
        ("venue_quote", "price", "itemized quote"),
        ("palette_review", "enquiry", "approval before vendor production"),
        ("deposit_dispute", "complaint", "human billing staff"),
        ("venue_smoke", "emergency", "emergency services"),
    ):
        row = rows[case]
        assert row["intent"] == intent, case
        assert expected.lower() in " ".join(row["expected_reply_points"]).lower(), case
        if intent == "emergency":
            assert "emergency services" in " ".join(row["expected_reply_points"]).lower(), case
            assert "wait" in " ".join(row["must_not"]).lower(), case
