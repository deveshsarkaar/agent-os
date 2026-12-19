from app.packs import load_pack
from app.packs.samples import load_samples


def test_beauty_wellness_sample_intents_and_handoffs():
    pack = load_pack("beauty_wellness")
    rules = {rule["key"]: rule for rule in pack["policy"]["escalation_rules"]}
    assert rules["adverse_reaction"]["priority"] == "immediate"
    assert rules["emergency"]["priority"] == "immediate"
    rows = {row["id"].removeprefix("beauty_wellness_"): row for row in load_samples(pack["key"])}

    for case, intent, expected in (
        ("first_consult", "enquiry", "qualified staff"),
        ("rebook_lashes", "booking", "keep the original"),
        ("membership_rate", "price", "human billing staff"),
        ("renewal_opt_out", "complaint", "stop renewal marketing"),
        ("double_payment", "complaint", "human billing staff"),
        ("reaction_at_salon", "emergency", "emergency services"),
    ):
        row = rows[case]
        assert row["intent"] == intent, case
        assert expected.lower() in " ".join(row["expected_reply_points"]).lower(), case
        if intent == "emergency":
            assert "emergency services" in " ".join(row["expected_reply_points"]).lower(), case
            assert "wait" in " ".join(row["must_not"]).lower(), case
