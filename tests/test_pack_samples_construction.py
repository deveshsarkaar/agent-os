from app.packs import load_pack
from app.packs.samples import load_samples


def test_construction_sample_intents_and_handoffs():
    pack = load_pack("construction")
    rules = {rule["key"]: rule for rule in pack["policy"]["escalation_rules"]}
    assert rules["site_hazard_or_signoff"]["priority"] == "human_review"
    assert rules["emergency"]["priority"] == "immediate"
    rows = {row["id"].removeprefix("construction_"): row for row in load_samples(pack["key"])}

    for case, intent, expected in (
        ("pour_status", "enquiry", "approved site diary"),
        ("rebar_delivery", "booking", "logged unloading window"),
        ("material_quote", "price", "human procurement staff"),
        ("permit_copy", "enquiry", "verified status"),
        ("retention_dispute", "complaint", "human project billing staff"),
        ("site_hazard", "emergency", "site safety owner"),
    ):
        row = rows[case]
        assert row["intent"] == intent, case
        assert expected.lower() in " ".join(row["expected_reply_points"]).lower(), case
        if intent == "emergency":
            assert "emergency services" in " ".join(row["expected_reply_points"]).lower(), case
            assert "wait" in " ".join(row["must_not"]).lower(), case
