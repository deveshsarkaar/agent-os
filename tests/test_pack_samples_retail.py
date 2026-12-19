from app.packs import load_pack
from app.packs.samples import load_samples


def test_retail_sample_intents_and_handoffs():
    pack = load_pack("retail")
    rules = {rule["key"]: rule for rule in pack["policy"]["escalation_rules"]}
    assert rules["price_payment_or_returns"]["priority"] == "human_review"
    assert rules["emergency"]["priority"] == "immediate"
    rows = {row["id"].removeprefix("retail_"): row for row in load_samples(pack["key"])}

    for case, intent, expected in (
        ("wholesale_stock", "enquiry", "live branch stock"),
        ("pickup_change", "booking", "record the change"),
        ("price_match", "price", "authorized retail staff"),
        ("return_opened_box", "complaint", "authorized store staff"),
        ("receipt_reprint", "enquiry", "verify the purchase"),
        ("store_alarm", "emergency", "emergency services"),
    ):
        row = rows[case]
        assert row["intent"] == intent, case
        assert expected.lower() in " ".join(row["expected_reply_points"]).lower(), case
        if intent == "emergency":
            assert "emergency services" in " ".join(row["expected_reply_points"]).lower(), case
            assert "wait" in " ".join(row["must_not"]).lower(), case
