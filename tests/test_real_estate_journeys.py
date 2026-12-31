"""End-to-end real-estate journeys on the base (platform-foundation) surface.

One test per journey: buyer, seller, landlord, tenant, builder, channel
partner, NRI.  Deep flows that live only in open PR #168 (builder
projects/units/price sheets, channel-partner commissions, leases/rent
invoices, NRI desk, portal intake) are NOT duplicated here; these tests
exercise what base actually offers each journey and
docs/real-estate-journey-audit.md records what awaits #168.
"""
import uuid
from datetime import datetime, timedelta, timezone

from app.db import SessionLocal
from app.followups import LeadState, due_touch, needs_call
from app.listings import Listing, Requirement, match as listing_match, whatsapp_text
from app.models import Tenant


def register(client):
    email = "journey-%s@example.com" % uuid.uuid4().hex[:10]
    resp = client.post("/api/auth/register", json={
        "email": email, "password": "strong-pass-123",
        "company": "Journey " + email, "industry": "real-estate"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    with SessionLocal() as db:
        slug = db.get(Tenant, body["tenant_id"]).slug
    return {"Authorization": "Bearer " + body["token"]}, body["tenant_id"], slug


def intake(client, slug, name="Riya", phone="9876543210", source="portal",
           message="2BHK chahiye", budget=8_000_000):
    resp = client.post("/api/leads", json={
        "tenant": slug, "name": name, "phone": phone, "source": source,
        "message": message, "budget": budget})
    assert resp.status_code == 200, resp.text
    return resp.json()


def add_property(client, headers, **overrides):
    payload = {"title": "Skyline 2BHK", "locality": "Vijay Nagar",
               "city": "Indore", "property_type": "apartment",
               "price": 8_000_000, "bhk": 2}
    payload.update(overrides)
    resp = client.post("/api/properties", headers=headers, json=payload)
    assert resp.status_code == 201, resp.text
    return resp.json()


def slot(days=2, hour=11):
    base = datetime.now(timezone.utc) + timedelta(days=days)
    return base.replace(hour=hour, minute=0, second=0, microsecond=0)


def book(client, headers, lead_id, property_id, when=None):
    return client.post("/api/visits", headers=headers, json={
        "lead_id": lead_id, "property_id": property_id,
        "slot_at": (when or slot()).isoformat()})


def set_status(client, headers, lead_id, status):
    return client.patch("/api/leads/%d/status" % lead_id, headers=headers,
                        json={"status": status})


def followup(client, headers, lead_id, visit_id=None, channel="whatsapp",
             due_days=1, key=None):
    payload = {"lead_id": lead_id, "visit_id": visit_id, "channel": channel,
               "due_at": (datetime.now(timezone.utc)
                          + timedelta(days=due_days)).isoformat(),
               "idempotency_key": key or uuid.uuid4().hex}
    return client.post("/api/followups", headers=headers, json=payload)


def matched_ids(client, headers, budget=8_000_000, area="Vijay Nagar", bhk=2):
    resp = client.get("/api/properties/match", headers=headers, params={
        "budget": budget, "area": area, "bhk": bhk})
    assert resp.status_code == 200, resp.text
    return [m["id"] for m in resp.json()["matches"]]


def test_buyer_journey_intake_to_won(client):
    headers, _, slug = register(client)
    prop = add_property(client, headers)
    lead = intake(client, slug)
    assert lead["duplicate"] is False
    # Same buyer, same source, same day: one lead, one run.
    again = intake(client, slug)
    assert again["duplicate"] is True and again["lead_id"] == lead["lead_id"]
    assert prop["id"] in matched_ids(client, headers)

    for target in ("contacted", "qualified"):
        resp = set_status(client, headers, lead["lead_id"], target)
        assert resp.status_code == 200 and resp.json()["status"] == target, resp.text
    visit = book(client, headers, lead["lead_id"], prop["id"])
    assert visit.status_code == 201, visit.text
    assert set_status(client, headers, lead["lead_id"],
                      "visit_booked").status_code == 200
    done = client.patch("/api/visits/%d/outcome" % visit.json()["id"],
                        headers=headers, json={"outcome": "completed"})
    assert done.status_code == 200 and done.json()["status"] == "completed"

    task = followup(client, headers, lead["lead_id"], visit.json()["id"])
    assert task.status_code == 201, task.text
    completed = client.post("/api/followups/%d/complete" % task.json()["id"],
                            headers=headers, json={"note": "price discussed"})
    assert completed.json()["status"] == "completed"

    for target in ("negotiation", "won"):
        assert set_status(client, headers, lead["lead_id"],
                          target).status_code == 200
    # Terminal: won cannot move again; re-applying won is a no-op.
    assert set_status(client, headers, lead["lead_id"], "lost").status_code == 409
    noop = set_status(client, headers, lead["lead_id"], "won")
    assert noop.status_code == 200 and noop.json()["changed"] is False

    sold = client.patch("/api/properties/%d" % prop["id"], headers=headers,
                        json={"status": "sold"})
    assert sold.json()["status"] == "sold"
    assert prop["id"] not in matched_ids(client, headers)

    listed = client.get("/api/leads", headers=headers).json()["leads"]
    assert listed[0]["status"] == "won" and listed[0]["status_changed_at"]
    totals = client.get("/api/reports/summary?days=7",
                        headers=headers).json()["totals"]
    # visits_completed counts by slot day (future slot), booked by creation.
    assert totals["leads"] == 1 and totals["visits_booked"] == 1
    assert totals["inventory"]["sold"] == 1


def test_seller_journey_listing_to_sold_blocks_pending_visits(client):
    headers, _, slug = register(client)
    prop = add_property(client, headers, title="Owner 3BHK", bhk=3,
                        price=12_000_000)
    # Price correction keeps it matchable at the new price.
    client.patch("/api/properties/%d" % prop["id"], headers=headers,
                 json={"price": 11_000_000})
    assert prop["id"] in matched_ids(client, headers, budget=11_000_000, bhk=3)
    lead = intake(client, slug, phone="9000000011", budget=11_000_000)
    visit = book(client, headers, lead["lead_id"], prop["id"]).json()

    client.patch("/api/properties/%d" % prop["id"], headers=headers,
                 json={"status": "sold"})
    # Pending visit on a sold home: no reschedule, no completion, cancel ok.
    moved = client.post("/api/visits/%d/reschedule" % visit["id"],
                        headers=headers, json={"slot_at": slot(4).isoformat()})
    assert moved.status_code == 409, moved.text
    completed = client.patch("/api/visits/%d/outcome" % visit["id"],
                             headers=headers, json={"outcome": "completed"})
    assert completed.status_code == 409, completed.text
    cancelled = client.post("/api/visits/%d/cancel" % visit["id"],
                            headers=headers, json={"note": "sold"})
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"
    # Sold inventory cannot be booked or matched again; archive is idempotent.
    assert book(client, headers, lead["lead_id"], prop["id"],
                slot(5)).status_code == 409
    assert prop["id"] not in matched_ids(client, headers, budget=11_000_000, bhk=3)
    for _ in range(2):
        archived = client.post("/api/properties/%d/archive" % prop["id"],
                               headers=headers)
        assert archived.json()["status"] == "archived"


def test_landlord_journey_rental_listing_on_base_surface(client):
    """Base has no lease/rent-invoice flow (PR #168); a rental listing,
    tenant lead, visit and follow-up must still work end to end."""
    headers, _, slug = register(client)
    rental = add_property(client, headers, title="2BHK rent Vijay Nagar",
                          property_type="rent", price=25_000)
    lead = intake(client, slug, name="Tenant", phone="9000000022",
                  source="rental-portal", message="rent par 2BHK", budget=25_000)
    assert rental["id"] in matched_ids(client, headers, budget=25_000)
    visit = book(client, headers, lead["lead_id"], rental["id"])
    assert visit.status_code == 201, visit.text
    task = followup(client, headers, lead["lead_id"], visit.json()["id"],
                    channel="call")
    assert task.status_code == 201
    listed = client.get("/api/properties", headers=headers,
                        params={"property_type": "rent"}).json()
    assert listed["total"] == 1 and listed["properties"][0]["id"] == rental["id"]


def test_tenant_journey_visit_and_due_followup(client):
    headers, _, slug = register(client)
    rental = add_property(client, headers, title="1BHK rent", bhk=1,
                          property_type="rent", price=12_000)
    lead = intake(client, slug, name="Aman", phone="9000000033",
                  source="walk-in", message="1BHK rent", budget=12_000)
    assert set_status(client, headers, lead["lead_id"],
                      "contacted").status_code == 200
    assert set_status(client, headers, lead["lead_id"],
                      "qualified").status_code == 200
    visit = book(client, headers, lead["lead_id"], rental["id"])
    assert visit.status_code == 201
    assert set_status(client, headers, lead["lead_id"],
                      "visit_booked").status_code == 200
    # Overdue follow-up flips to due exactly once, nothing is sent.
    task = followup(client, headers, lead["lead_id"], visit.json()["id"],
                    due_days=-1).json()
    marked = client.post("/api/followups/mark-due", headers=headers).json()
    assert task["id"] in [t["id"] for t in marked["marked_due"]]
    again = client.post("/api/followups/mark-due", headers=headers).json()
    assert task["id"] not in [t["id"] for t in again["marked_due"]]


def test_builder_journey_units_match_until_sold(client):
    """Base: builder units are plain listings. Projects/units/price
    sheets await PR #168; selling one unit must not hide the rest."""
    headers, _, _ = register(client)
    units = [add_property(client, headers,
                          title="Green Heights Tower A unit %d" % n,
                          property_type="builder-flat")
             for n in (101, 102, 103)]
    ids = matched_ids(client, headers)
    assert all(u["id"] in ids for u in units)
    client.patch("/api/properties/%d" % units[0]["id"], headers=headers,
                 json={"status": "sold"})
    ids = matched_ids(client, headers)
    assert units[0]["id"] not in ids
    assert units[1]["id"] in ids and units[2]["id"] in ids
    listed = client.get("/api/properties", headers=headers, params={
        "property_type": "builder-flat", "status": "active"}).json()
    assert listed["total"] == 2


def test_channel_partner_journey_sourced_lead(client):
    """Base: partner attribution is the lead source. Partner records,
    assignment and commission await PR #168."""
    headers, _, slug = register(client)
    prop = add_property(client, headers)
    lead = intake(client, slug, phone="9000000044",
                  source="channel-partner:sharma-associates")
    assert lead["duplicate"] is False
    # Same buyer via a second partner is a separate sourced lead today.
    other = intake(client, slug, phone="9000000044",
                   source="channel-partner:verma-realty")
    assert other["duplicate"] is False and other["lead_id"] != lead["lead_id"]
    visit = book(client, headers, lead["lead_id"], prop["id"])
    assert visit.status_code == 201
    listed = client.get("/api/leads", headers=headers).json()["leads"]
    sources = {row["source"] for row in listed}
    assert sources == {"channel-partner:sharma-associates",
                       "channel-partner:verma-realty"}


def test_nri_journey_international_lead_and_timezone_slot(client):
    """Base: international phone, email follow-up, tz-aware visit slot.
    The NRI desk (timezone-aware replies) awaits PR #168."""
    headers, _, slug = register(client)
    prop = add_property(client, headers)
    lead = intake(client, slug, name="NRI Buyer", phone="+1 415 555 0132",
                  source="nri-desk", message="Dubai se, video visit chahiye")
    assert lead["duplicate"] is False
    ist = timezone(timedelta(hours=5, minutes=30))
    when = (datetime.now(ist) + timedelta(days=3)).replace(
        hour=18, minute=0, second=0, microsecond=0)
    visit = book(client, headers, lead["lead_id"], prop["id"], when)
    assert visit.status_code == 201, visit.text
    assert datetime.fromisoformat(visit.json()["slot_at"]) == \
        when.astimezone(timezone.utc)
    task = followup(client, headers, lead["lead_id"], visit.json()["id"],
                    channel="email")
    assert task.status_code == 201 and task.json()["channel"] == "email"
    # No invented options when nothing matches the NRI's requirement.
    text = whatsapp_text(listing_match(
        Requirement(budget=1_000_000, bhk=5, locality="Nowhere"),
        [Listing(id="1", title="Skyline", locality="Vijay Nagar",
                 price=8_000_000, bhk=2)]))
    assert "koi option nahi" in text


def test_journey_isolation_and_validation(client):
    headers_a, _, slug_a = register(client)
    headers_b, _, _ = register(client)
    lead = intake(client, slug_a, phone="9000000055")
    # Another tenant cannot move, see or book against this lead.
    assert set_status(client, headers_b, lead["lead_id"],
                      "contacted").status_code == 404
    assert client.get("/api/leads", headers=headers_b).json()["leads"] == []
    # Unknown status 422, illegal jump 409, unauthenticated 401.
    assert set_status(client, headers_a, lead["lead_id"],
                      "closed").status_code == 422
    assert set_status(client, headers_a, lead["lead_id"], "won").status_code == 409
    assert client.patch("/api/leads/%d/status" % lead["lead_id"],
                        json={"status": "contacted"}).status_code == 401
    # Intake validation: non-positive budget and over-long fields are 422.
    for patch in ({"budget": 0}, {"budget": -100}, {"name": "x" * 201},
                  {"source": "x" * 121}, {"message": "x" * 4001}):
        payload = {"tenant": slug_a, "name": "Riya", "phone": "9000000066",
                   "source": "portal", "message": "", "budget": 100}
        payload.update(patch)
        assert client.post("/api/leads", json=payload).status_code == 422, patch


def test_won_lead_gets_no_followup_touch_or_call():
    now = datetime(2026, 12, 31, 12, 0, tzinfo=timezone.utc)
    for stage in ("won", "lost", "closed"):
        lead = LeadState(score=95, stage=stage,
                         last_contact_at=now - timedelta(days=10))
        assert due_touch(lead, now) is None, stage
        assert needs_call(lead, now) is False, stage
