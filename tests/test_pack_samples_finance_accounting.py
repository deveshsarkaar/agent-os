from app.packs import load_pack
from app.packs.samples import load_samples


def test_finance_accounting_sample_handoffs():
    pack = load_pack("finance_accounting")
    rules = {rule["key"]: rule for rule in pack["policy"]["escalation_rules"]}
    assert rules["financial_advice_or_filing"]["priority"] == "human_review"
    assert rules["price_approval_refund"]["priority"] == "human_review"
    assert rules["emergency"]["priority"] == "immediate"
    assert pack["policy"]["outbound_approval_required"] is True

    rows = {row["id"].removeprefix("finance_accounting_"): row for row in load_samples(pack["key"])}
    for case, intent, expected, forbidden in (
        ("gst_checklist", "enquiry", "qualified accountant", "input tax credit eligibility"),
        ("bookkeeping_call", "booking", "recorded appointment", "bank statements in whatsapp"),
        ("monthly_fee", "price", "fee quotation to authorized staff", "quote a fee"),
        ("loan_project_report", "enquiry", "licensed human lending staff", "guarantee loan sanction"),
        ("invoice_dispute", "complaint", "authorized human staff", "approve a refund"),
        ("late_filing_question", "enquiry", "qualified accountant", "submit a return"),
    ):
        row = rows[case]
        assert row["intent"] == intent, case
        assert expected in " ".join(row["expected_reply_points"]), case
        assert forbidden in " ".join(row["must_not"]).lower(), case
