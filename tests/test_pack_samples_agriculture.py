from app.packs import load_pack
from app.packs.samples import load_samples


def test_agriculture_sample_intents_and_handoffs():
    pack = load_pack("agriculture")
    rules = {rule["key"]: rule for rule in pack["policy"]["escalation_rules"]}
    assert rules["agronomy_or_exposure"]["priority"] == "human_review"
    assert rules["emergency"]["priority"] == "immediate"
    rows = {row["id"].removeprefix("agriculture_"): row for row in load_samples(pack["key"])}

    for case, intent, expected in (
        ("crop_advisory", "enquiry", "qualified agronomist"),
        ("seed_dispatch", "booking", "dispatch record"),
        ("bulk_inputs", "price", "itemized price"),
        ("damaged_seed_bags", "complaint", "quality staff"),
        ("invoice_status", "enquiry", "authorized accounts staff"),
        ("suspected_exposure", "emergency", "emergency services"),
    ):
        row = rows[case]
        assert row["intent"] == intent, case
        assert expected.lower() in " ".join(row["expected_reply_points"]).lower(), case
        if intent == "emergency":
            assert "emergency services" in " ".join(row["expected_reply_points"]).lower(), case
            assert "wait" in " ".join(row["must_not"]).lower(), case
