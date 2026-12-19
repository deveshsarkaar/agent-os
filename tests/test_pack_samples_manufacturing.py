from app.packs import load_pack
from app.packs.samples import load_samples


def test_manufacturing_sample_intents_and_handoffs():
    pack = load_pack("manufacturing")
    rules = {rule["key"]: rule for rule in pack["policy"]["escalation_rules"]}
    assert rules["unsafe_equipment"]["priority"] == "immediate"
    assert rules["emergency"]["priority"] == "immediate"
    rows = {row["id"].removeprefix("manufacturing_"): row for row in load_samples(pack["key"])}

    for case, intent, expected in (
        ("line_schedule", "enquiry", "approved production plan"),
        ("pickup_dock", "booking", "recorded pickup"),
        ("shortfall_quote", "price", "human materials owner"),
        ("qc_hold", "complaint", "human quality lead"),
        ("invoice_match", "complaint", "human finance staff"),
        ("machine_emergency", "emergency", "factory safety lead"),
    ):
        row = rows[case]
        assert row["intent"] == intent, case
        assert expected.lower() in " ".join(row["expected_reply_points"]).lower(), case
        if intent == "emergency":
            assert "emergency services" in " ".join(row["expected_reply_points"]).lower(), case
            assert "wait" in " ".join(row["must_not"]).lower(), case
