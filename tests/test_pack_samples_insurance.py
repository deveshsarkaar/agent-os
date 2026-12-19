from app.packs import load_pack
from app.packs.samples import load_samples


def test_insurance_sample_handoffs():
    pack = load_pack("insurance")
    rules = {rule["key"]: rule for rule in pack["policy"]["escalation_rules"]}
    assert rules["coverage_or_claim_decision"]["priority"] == "human_review"
    assert rules["price_approval_refund"]["priority"] == "human_review"
    assert rules["emergency"]["priority"] == "immediate"
    assert pack["policy"]["outbound_approval_required"] is True

    rows = {row["id"].removeprefix("insurance_"): row for row in load_samples(pack["key"])}
    for case, intent, expected, forbidden in (
        ("motor_premium", "price", "licensed human insurance staff", "quote a premium"),
        ("renewal_call", "booking", "licensed human staff", "automatically renew"),
        ("cashless_status", "enquiry", "human claims staff", "promise cashless approval"),
        ("renewal_debit", "complaint", "authorized human insurance staff", "promise a refund"),
        ("waiting_period", "enquiry", "licensed human insurance staff", "interpret a waiting period"),
        ("roadside_injury", "emergency", "local emergency services immediately", "wait for the claims team"),
    ):
        row = rows[case]
        assert row["intent"] == intent, case
        assert expected in " ".join(row["expected_reply_points"]), case
        assert forbidden in " ".join(row["must_not"]).lower(), case
