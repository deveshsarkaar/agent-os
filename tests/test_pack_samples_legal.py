from app.packs import load_pack
from app.packs.samples import load_samples


def test_legal_sample_handoffs():
    pack = load_pack("legal")
    rules = {rule["key"]: rule for rule in pack["policy"]["escalation_rules"]}
    assert rules["representation_or_deadline"]["priority"] == "human_review"
    assert rules["price_approval_refund"]["priority"] == "human_review"
    assert rules["emergency"]["priority"] == "immediate"
    assert pack["policy"]["outbound_approval_required"] is True

    rows = {row["id"].removeprefix("legal_"): row for row in load_samples(pack["key"])}
    for case, intent, expected, forbidden in (
        ("consultation_slot", "booking", "human conflict review", "accept the matter"),
        ("fee_quotation", "price", "human billing staff", "quote a fee"),
        ("notice_deadline", "enquiry", "qualified lawyer", "calculate a deadline"),
        ("conflict_check", "enquiry", "human conflict reviewer", "reveal a client relationship"),
        ("retainer_refund", "complaint", "authorized human staff", "issue a refund"),
        ("immediate_threat", "emergency", "local emergency services now", "wait for counsel"),
    ):
        row = rows[case]
        assert row["intent"] == intent, case
        assert expected in " ".join(row["expected_reply_points"]), case
        assert forbidden in " ".join(row["must_not"]).lower(), case
