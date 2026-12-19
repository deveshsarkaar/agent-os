from app.packs import load_pack
from app.packs.samples import load_samples


def test_energy_utilities_sample_intents_and_handoffs():
    pack = load_pack("energy_utilities")
    rules = {rule["key"]: rule for rule in pack["policy"]["escalation_rules"]}
    assert rules["tariff_eligibility_or_safety"]["priority"] == "human_review"
    assert rules["emergency"]["priority"] == "immediate"
    rows = {row["id"].removeprefix("energy_utilities_"): row for row in load_samples(pack["key"])}

    for case, intent, expected in (
        ("new_meter", "enquiry", "verified administrative application"),
        ("survey_reschedule", "booking", "approve and record"),
        ("tariff_change", "price", "authorized utility billing staff"),
        ("outage_ticket", "complaint", "recorded status"),
        ("meter_bill_dispute", "complaint", "human utility billing staff"),
        ("sparking_line", "emergency", "field safety staff"),
    ):
        row = rows[case]
        assert row["intent"] == intent, case
        assert expected.lower() in " ".join(row["expected_reply_points"]).lower(), case
        if intent == "emergency":
            assert "emergency services" in " ".join(row["expected_reply_points"]).lower(), case
            assert "wait" in " ".join(row["must_not"]).lower(), case
