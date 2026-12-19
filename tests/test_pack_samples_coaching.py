from app.packs import load_pack
from app.packs.samples import load_samples


def test_coaching_samples_keep_admissions_fees_and_advice_with_staff():
    pack = load_pack("coaching")
    policy_routes = {rule["activity"]: rule["route"] for rule in pack["escalation_rules"]}
    assert policy_routes["refund_request"] == "fees"
    assert policy_routes["result_guarantee_request"] == "counselling"
    rows = {row["id"].removeprefix("coaching_"): row for row in load_samples(pack["key"])}
    for case, intent, expected, forbidden in (
        ("admission_checklist", "enquiry", "admissions decision to human staff", "promise admission"),
        ("demo_class", "booking", "human approval", "slot was only requested"),
        ("move_batch", "booking", "human review", "without approval"),
        ("installment_fee", "price", "human fees coordinator", "invent instalment terms"),
        ("refund_after_dropout", "complaint", "human fees coordinator", "issue a refund"),
        ("rank_advice", "enquiry", "human counsellor", "promise marks, rank or selection"),
    ):
        row = rows[case]
        assert row["intent"] == intent
        assert expected in " ".join(row["expected_reply_points"])
        assert forbidden in " ".join(row["must_not"]).lower()
