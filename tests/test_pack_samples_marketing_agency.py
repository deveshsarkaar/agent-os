from app.packs import load_pack
from app.packs.samples import load_samples


def test_marketing_samples_respect_creative_signoff_and_media_spend():
    pack = load_pack("marketing_agency")
    workflow = next(item for item in pack["workflows"] if item["key"] == "content_cycle")
    assert workflow["steps"].index("approval") < workflow["steps"].index("publish")
    rows = {row["id"].removeprefix("marketing_agency_"): row for row in load_samples(pack["key"])}
    for case, intent, expected, forbidden in (
        ("competitor_angles", "enquiry", "public creative", "competitor dashboards"),
        ("short_form_brief", "enquiry", "draft for brand review", "guarantee virality"),
        ("retainer_scope", "price", "human account owner", "commit to media spend"),
        ("wrong_post", "complaint", "human publisher/account owner", "publish a correction without approval"),
        ("pacing_review", "booking", "verified review-call slot", "change bids, budgets"),
        ("creative_revision", "complaint", "get approval on the corrected asset", "shipped before review"),
    ):
        row = rows[case]
        assert row["intent"] == intent
        assert expected in " ".join(row["expected_reply_points"])
        assert forbidden in " ".join(row["must_not"]).lower()
