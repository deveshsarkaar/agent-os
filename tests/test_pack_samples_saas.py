from app.packs import load_pack
from app.packs.samples import load_samples


def test_saas_sample_intents_and_handoffs():
    pack = load_pack("saas")
    rules = {rule["key"]: rule for rule in pack["policy"]["escalation_rules"]}
    assert rules["account_security"]["priority"] == "human_review"
    assert rules["emergency"]["priority"] == "immediate"
    rows = {row["id"].removeprefix("saas_"): row for row in load_samples(pack["key"])}

    for case, intent, expected in (
        ("audit_export", "enquiry", "approved product documentation"),
        ("onboarding_demo", "booking", "demo calendar"),
        ("seat_price", "price", "human sales staff"),
        ("export_delay", "complaint", "authorized workspace record"),
        ("second_charge", "complaint", "human billing staff"),
        ("unknown_admin", "complaint", "human security staff"),
    ):
        row = rows[case]
        assert row["intent"] == intent, case
        assert expected.lower() in " ".join(row["expected_reply_points"]).lower(), case
        if intent == "emergency":
            assert "emergency services" in " ".join(row["expected_reply_points"]).lower(), case
            assert "wait" in " ".join(row["must_not"]).lower(), case
