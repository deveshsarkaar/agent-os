from app.packs import load_pack
from app.packs.samples import load_samples


def test_ecommerce_sample_intents_and_handoffs():
    pack = load_pack("ecommerce")
    rules = {rule["key"]: rule for rule in pack["policy"]["escalation_rules"]}
    assert rules["order_dispute"]["priority"] == "human_review"
    assert rules["emergency"]["priority"] == "immediate"
    rows = {row["id"].removeprefix("ecommerce_"): row for row in load_samples(pack["key"])}

    for case, intent, expected in (
        ("size_and_stock", "enquiry", "exact SKU"),
        ("pickup_window", "booking", "recorded pickup status"),
        ("promo_total", "price", "verified checkout total"),
        ("wrong_size_delivered", "complaint", "human store staff"),
        ("unsafe_charger", "complaint", "product-safety staff"),
        ("invoice_copy", "enquiry", "verify order ownership"),
    ):
        row = rows[case]
        assert row["intent"] == intent, case
        assert expected.lower() in " ".join(row["expected_reply_points"]).lower(), case
        if intent == "emergency":
            assert "emergency services" in " ".join(row["expected_reply_points"]).lower(), case
            assert "wait" in " ".join(row["must_not"]).lower(), case
