from app.packs import load_pack
from app.packs.samples import load_samples


def test_search_visibility_agency_sample_intents_and_handoffs():
    pack = load_pack("search_visibility_agency")
    rules = {rule["key"]: rule for rule in pack["policy"]["escalation_rules"]}
    assert rules["guarantees_or_account_changes"]["priority"] == "human_review"
    assert rules["emergency"]["priority"] == "immediate"
    rows = {row["id"].removeprefix("search_visibility_agency_"): row for row in load_samples(pack["key"])}

    for case, intent, expected in (
        ("answer_visibility", "enquiry", "observed citations"),
        ("listing_review", "booking", "separate staff-approved task"),
        ("seo_retainer", "price", "human account owner"),
        ("suspicious_reviews", "complaint", "platform\u2019s rules"),
        ("spend_pacing", "complaint", "human account owner"),
        ("revised_title", "enquiry", "draft for human approval"),
    ):
        row = rows[case]
        assert row["intent"] == intent, case
        assert expected.lower() in " ".join(row["expected_reply_points"]).lower(), case
        if intent == "emergency":
            assert "emergency services" in " ".join(row["expected_reply_points"]).lower(), case
            assert "wait" in " ".join(row["must_not"]).lower(), case
