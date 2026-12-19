from app.packs import load_pack
from app.packs.samples import load_samples


def test_hospitality_sample_intents_and_handoffs():
    pack = load_pack("hospitality")
    rules = {rule["key"]: rule for rule in pack["policy"]["escalation_rules"]}
    assert rules["food_safety"]["priority"] == "immediate"
    assert rules["emergency"]["priority"] == "immediate"
    rows = {row["id"].removeprefix("hospitality_"): row for row in load_samples(pack["key"])}

    for case, intent, expected in (
        ("terrace_table", "booking", "recorded table"),
        ("late_checkin", "enquiry", "verify the property"),
        ("group_menu", "price", "authorized venue staff"),
        ("allergy_check", "enquiry", "venue lead immediately"),
        ("duplicate_cover", "complaint", "human venue staff"),
        ("guest_reaction", "emergency", "emergency services"),
    ):
        row = rows[case]
        assert row["intent"] == intent, case
        assert expected.lower() in " ".join(row["expected_reply_points"]).lower(), case
        if intent == "emergency":
            assert "emergency services" in " ".join(row["expected_reply_points"]).lower(), case
            assert "wait" in " ".join(row["must_not"]).lower(), case
