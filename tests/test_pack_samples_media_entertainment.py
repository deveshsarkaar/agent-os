from app.packs import load_pack
from app.packs.samples import load_samples


def test_media_entertainment_sample_intents_and_handoffs():
    pack = load_pack("media_entertainment")
    rules = {rule["key"]: rule for rule in pack["policy"]["escalation_rules"]}
    assert rules["rights_or_consent"]["priority"] == "human_review"
    assert rules["emergency"]["priority"] == "immediate"
    rows = {row["id"].removeprefix("media_entertainment_"): row for row in load_samples(pack["key"])}

    for case, intent, expected in (
        ("episode_research", "enquiry", "current public sources"),
        ("voiceover_record", "booking", "recorded slot"),
        ("sponsor_rate", "price", "authorized human sponsor team"),
        ("music_clearance", "enquiry", "editorial rights staff"),
        ("guest_consent", "complaint", "human editorial rights team"),
        ("wrong_episode_listing", "complaint", "editorial sign-off"),
    ):
        row = rows[case]
        assert row["intent"] == intent, case
        assert expected.lower() in " ".join(row["expected_reply_points"]).lower(), case
        if intent == "emergency":
            assert "emergency services" in " ".join(row["expected_reply_points"]).lower(), case
            assert "wait" in " ".join(row["must_not"]).lower(), case
