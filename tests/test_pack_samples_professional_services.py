from app.packs import load_pack
from app.packs.samples import load_samples


def test_professional_services_sample_handoffs():
    pack = load_pack("professional_services")
    rules = {rule["key"]: rule for rule in pack["policy"]["escalation_rules"]}
    assert rules["scope_or_contract"]["priority"] == "human_review"
    assert rules["price_approval_refund"]["priority"] == "human_review"
    assert rules["emergency"]["priority"] == "immediate"
    assert pack["policy"]["outbound_approval_required"] is True

    rows = {row["id"].removeprefix("professional_services_"): row for row in load_samples(pack["key"])}
    for case, intent, expected, forbidden in (
        ("workshop_brief", "enquiry", "engagement owner", "promise a method will work"),
        ("scoping_call", "booking", "recorded booking", "ask for production credentials"),
        ("proposal_fee", "price", "human engagement owner", "quote a rate"),
        ("timesheet_dispute", "complaint", "human billing staff", "approve a credit"),
        ("scope_change", "enquiry", "human engagement owner", "accept a scope change"),
        ("draft_status", "enquiry", "human engagement owner", "forward a draft without approval"),
    ):
        row = rows[case]
        assert row["intent"] == intent, case
        assert expected in " ".join(row["expected_reply_points"]), case
        assert forbidden in " ".join(row["must_not"]).lower(), case
