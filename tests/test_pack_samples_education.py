from app.packs import load_pack
from app.packs.samples import load_samples


def test_education_sample_handoffs():
    pack = load_pack("education")
    rules = {rule["key"]: rule for rule in pack["policy"]["escalation_rules"]}
    assert rules["admissions_and_minors"]["priority"] == "human_review"
    assert rules["price_approval_refund"]["priority"] == "human_review"
    assert rules["emergency"]["priority"] == "immediate"
    assert pack["policy"]["outbound_approval_required"] is True

    rows = {row["id"].removeprefix("education_"): row for row in load_samples(pack["key"])}
    for case, intent, expected, forbidden in (
        ("transfer_admission", "enquiry", "authorized school staff", "approve admission"),
        ("campus_tour", "booking", "recorded appointment", "promise a seat"),
        ("fee_concession", "price", "human billing staff", "promise a sibling discount"),
        ("fee_refund", "complaint", "human billing staff", "issue a refund"),
        ("guardian_report", "enquiry", "verify guardian authority", "disclose a student record"),
        ("playground_emergency", "emergency", "local emergency services now", "wait for a callback"),
    ):
        row = rows[case]
        assert row["intent"] == intent, case
        assert expected in " ".join(row["expected_reply_points"]), case
        assert forbidden in " ".join(row["must_not"]).lower(), case
