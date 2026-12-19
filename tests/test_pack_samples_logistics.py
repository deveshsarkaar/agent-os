from app.packs import load_pack
from app.packs.samples import load_samples


def test_logistics_sample_intents_and_handoffs():
    pack = load_pack("logistics")
    rules = {rule["key"]: rule for rule in pack["policy"]["escalation_rules"]}
    assert rules["transport_safety"]["priority"] == "human_review"
    assert rules["emergency"]["priority"] == "immediate"
    rows = {row["id"].removeprefix("logistics_"): row for row in load_samples(pack["key"])}

    for case, intent, expected in (
        ("shipment_scan", "enquiry", "recorded scan"),
        ("dock_appointment", "booking", "recorded appointment"),
        ("freight_quote", "price", "human freight staff"),
        ("proof_of_delivery", "enquiry", "receiver authority"),
        ("extra_detention", "complaint", "human billing staff"),
        ("truck_incident", "emergency", "incident duty officer"),
    ):
        row = rows[case]
        assert row["intent"] == intent, case
        assert expected.lower() in " ".join(row["expected_reply_points"]).lower(), case
        if intent == "emergency":
            assert "emergency services" in " ".join(row["expected_reply_points"]).lower(), case
            assert "wait" in " ".join(row["must_not"]).lower(), case
