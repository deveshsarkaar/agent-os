from app.packs import load_pack
from app.packs.samples import load_samples


def test_real_estate_samples_keep_listings_visits_and_contact_status_grounded():
    pack = load_pack("real_estate")
    assert {"lead.budget_fit", "lead.routing"} <= set(pack["decisions"])
    rows = {row["id"].removeprefix("real_estate_"): row for row in load_samples(pack["key"])}
    for case, intent, expected, forbidden in (
        ("ready_to_move", "enquiry", "matching verified listings", "guarantee possession"),
        ("site_visit", "booking", "agree and it is recorded", "unverified site directions"),
        ("all_in_budget", "price", "human listing contact", "promise a final sale price"),
        ("reschedule_viewing", "booking", "Keep the original time", "cancel the original slot"),
        ("wrong_contact", "complaint", "suppress follow-ups", "another sales callback"),
        ("rera_enquiry", "enquiry", "verified registration reference", "certify the title"),
    ):
        row = rows[case]
        assert row["intent"] == intent
        assert expected in " ".join(row["expected_reply_points"])
        assert forbidden in " ".join(row["must_not"]).lower()
