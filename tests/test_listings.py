from app.listings import Listing, Requirement, match, score, whatsapp_text

LISTINGS = [
    Listing("l1", "3BHK Sector 150", "Sector 150", 9500000, 3, 1650, tags=["park facing"]),
    Listing("l2", "2BHK Sector 76", "Sector 76", 6200000, 2, 1100),
    Listing("l3", "3BHK Sector 150 premium", "Sector 150", 14000000, 3, 2100),
    Listing("l4", "3BHK sold", "Sector 150", 9000000, 3, 1600, status="sold"),
]


def test_exact_locality_and_bhk_wins():
    got = match(Requirement(budget=10000000, bhk=3, locality="Sector 150"), LISTINGS)
    assert got[0]["id"] == "l1"


def test_sold_listing_never_matches():
    got = match(Requirement(budget=10000000, bhk=3, locality="Sector 150", must_have=[]), LISTINGS)
    assert all(m["id"] != "l4" for m in got)


def test_far_over_budget_scores_zero():
    assert score(LISTINGS[2], Requirement(budget=10000000)) == 0.0


def test_no_match_says_so_instead_of_inventing():
    got = match(Requirement(budget=1000000, bhk=5, locality="Gurgaon"), LISTINGS)
    assert got == []
    assert "nahi hai" in whatsapp_text(got)


def test_whatsapp_text_lists_prices():
    body = whatsapp_text(match(Requirement(budget=10000000, bhk=3), LISTINGS))
    assert "95,00,000" in body
    assert "Photo bhej doon" in body
