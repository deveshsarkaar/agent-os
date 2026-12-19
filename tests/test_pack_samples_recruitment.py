from app.packs import load_pack
from app.packs.samples import load_samples


def test_recruitment_sample_handoffs():
    pack = load_pack("recruitment")
    rules = {rule["key"]: rule for rule in pack["policy"]["escalation_rules"]}
    assert rules["selection_or_compensation"]["priority"] == "human_review"
    assert rules["price_approval_refund"]["priority"] == "human_review"
    assert rules["emergency"]["priority"] == "immediate"
    assert pack["policy"]["outbound_approval_required"] is True

    rows = {row["id"].removeprefix("recruitment_"): row for row in load_samples(pack["key"])}
    for case, intent, expected, forbidden in (
        ("interview_reschedule", "booking", "recorded replacement", "cancel the old slot"),
        ("application_status", "enquiry", "human hiring team", "infer shortlisting"),
        ("agency_fee", "price", "human recruiter or account owner", "quote a placement fee"),
        ("offer_ctc", "enquiry", "human hiring staff", "approve compensation"),
        ("candidate_fee_refund", "complaint", "authorized human staff", "approve a refund"),
        ("venue_emergency", "emergency", "local emergency services immediately", "tell them to wait"),
    ):
        row = rows[case]
        assert row["intent"] == intent, case
        assert expected in " ".join(row["expected_reply_points"]), case
        assert forbidden in " ".join(row["must_not"]).lower(), case
