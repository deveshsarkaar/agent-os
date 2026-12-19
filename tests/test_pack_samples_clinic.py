from app.packs import load_pack
from app.packs.samples import load_samples


def test_clinic_samples_keep_medical_emergencies_and_billing_with_staff():
    pack = load_pack("clinic")
    policy = {rule["key"]: rule for rule in pack["policy"]["escalation_rules"]}
    assert policy["emergency"]["priority"] == "immediate"
    assert policy["complaint"]["route"] == "clinic_staff"
    assert policy["price_negotiation"]["route"] == "clinic_billing_staff"
    rows = {row["id"].removeprefix("clinic_"): row for row in load_samples(pack["key"])}
    for case, intent, expected, forbidden in (
        ("branch_hours", "enquiry", "current hours", "guess opening hours"),
        ("appointment_slot", "booking", "staff approval", "confirmed from a request alone"),
        ("invoice_copy", "enquiry", "identity verification", "request card details"),
        ("consultation_fee", "price", "human billing staff", "quote a visit fee"),
        ("refund_dispute", "complaint", "human clinic staff", "refund is approved"),
        ("breathing_emergency", "emergency", "local emergency services now", "wait for a callback"),
    ):
        row = rows[case]
        assert row["intent"] == intent
        assert expected in " ".join(row["expected_reply_points"])
        assert forbidden in " ".join(row["must_not"]).lower()
