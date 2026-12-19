from app.packs import load_pack
from app.packs.samples import load_samples


def test_telecom_sample_intents_and_handoffs():
    pack = load_pack("telecom")
    rules = {rule["key"]: rule for rule in pack["policy"]["escalation_rules"]}
    assert rules["account_misuse_or_hazard"]["priority"] == "immediate"
    assert rules["emergency"]["priority"] == "immediate"
    rows = {row["id"].removeprefix("telecom_"): row for row in load_samples(pack["key"])}

    for case, intent, expected in (
        ("fiber_availability", "enquiry", "approved serviceability record"),
        ("technician_window", "booking", "recorded visit"),
        ("plan_install_cost", "price", "human telecom staff"),
        ("double_charge", "complaint", "human billing staff"),
        ("unexpected_sim_change", "complaint", "authorized account security team"),
        ("fallen_cable", "emergency", "field safety staff"),
    ):
        row = rows[case]
        assert row["intent"] == intent, case
        assert expected.lower() in " ".join(row["expected_reply_points"]).lower(), case
        if intent == "emergency":
            assert "emergency services" in " ".join(row["expected_reply_points"]).lower(), case
            assert "wait" in " ".join(row["must_not"]).lower(), case
