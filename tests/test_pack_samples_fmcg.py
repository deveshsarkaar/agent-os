from app.packs import load_pack
from app.packs.samples import load_samples


def test_fmcg_sample_intents_and_handoffs():
    pack = load_pack("fmcg")
    rules = {rule["key"]: rule for rule in pack["policy"]["escalation_rules"]}
    assert rules["food_safety"]["priority"] == "immediate"
    assert rules["emergency"]["priority"] == "immediate"
    rows = {row["id"].removeprefix("fmcg_"): row for row in load_samples(pack["key"])}

    for case, intent, expected in (
        ("carton_availability", "enquiry", "approved distributor inventory"),
        ("loading_window", "booking", "recorded loading slot"),
        ("distributor_margin", "price", "human distributor staff"),
        ("batch_label", "enquiry", "quality staff"),
        ("leaking_cases", "complaint", "human quality owner"),
        ("food_reaction", "emergency", "emergency services"),
    ):
        row = rows[case]
        assert row["intent"] == intent, case
        assert expected.lower() in " ".join(row["expected_reply_points"]).lower(), case
        if intent == "emergency":
            assert "emergency services" in " ".join(row["expected_reply_points"]).lower(), case
            assert "wait" in " ".join(row["must_not"]).lower(), case
