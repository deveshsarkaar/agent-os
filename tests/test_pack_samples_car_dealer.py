from app.packs import load_pack
from app.packs.samples import load_samples


def test_car_dealer_samples_follow_inventory_booking_and_price_rules():
    pack = load_pack("car_dealer")
    activities = {item["slug"]: item for item in pack["activities"]}
    departments = {dept["key"]: dept for dept in pack["departments"]}
    rows = {row["id"].removeprefix("car_dealer_"): row for row in load_samples(pack["key"])}
    for case, activity, intent, expected, forbidden in (
        ("variant_stock", "stock-check", "enquiry", "current dealer stock", "matching live inventory"),
        ("test_drive", "test-drive-request", "booking", "staff approval", "confirmed reservation"),
        ("on_road_price", "price-handoff", "price", "human Sales adviser", "on-road price"),
        ("loan_status", "finance-status", "enquiry", "human finance adviser", "loan approval"),
        ("workshop_delay", "service-status", "complaint", "recorded status", "invent a pickup time"),
        ("stop_sales_calls", "sales-followup", "complaint", "stop promotional follow-up", "after an opt-out"),
    ):
        row = rows[case]
        dept = departments[activities[activity]["departments"][0]]
        assert row["intent"] == intent
        assert expected in " ".join(row["expected_reply_points"])
        assert forbidden in " ".join(row["must_not"]).lower()
        assert any(f"Route: {dept['name']} / {agent['role']}" in row["expected_reply_points"] for agent in dept["agents"])
