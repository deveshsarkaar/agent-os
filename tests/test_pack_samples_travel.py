from app.packs import load_pack
from app.packs.samples import load_samples


def test_travel_sample_intents_and_handoffs():
    pack = load_pack("travel")
    rules = {rule["key"]: rule for rule in pack["policy"]["escalation_rules"]}
    assert rules["visa_booking_or_stranded"]["priority"] == "human_review"
    assert rules["emergency"]["priority"] == "immediate"
    rows = {row["id"].removeprefix("travel_"): row for row in load_samples(pack["key"])}

    for case, intent, expected in (
        ("rail_itinerary", "enquiry", "verified route and schedule"),
        ("planning_call", "booking", "recorded consultation"),
        ("package_breakdown", "price", "authorized human staff"),
        ("visa_transit", "enquiry", "qualified human travel-document staff"),
        ("cancelled_transfer", "complaint", "human disruption desk"),
        ("traveller_emergency", "emergency", "emergency services"),
    ):
        row = rows[case]
        assert row["intent"] == intent, case
        assert expected.lower() in " ".join(row["expected_reply_points"]).lower(), case
        if intent == "emergency":
            assert "emergency services" in " ".join(row["expected_reply_points"]).lower(), case
            assert "wait" in " ".join(row["must_not"]).lower(), case
