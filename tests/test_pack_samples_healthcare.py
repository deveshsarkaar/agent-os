from app.packs import load_pack
from app.packs.samples import load_samples


def test_healthcare_samples_route_clinical_claims_and_emergencies_to_humans():
    pack = load_pack("healthcare")
    assert {"appointment.urgency", "data.disclosure"} <= set(pack["decisions"])
    rows = {row["id"].removeprefix("healthcare_"): row for row in load_samples(pack["key"])}
    for case, intent, expected, forbidden in (
        ("followup_slot", "booking", "human clinic staff", "triage"),
        ("scan_prep", "enquiry", "human care staff", "stopping medication"),
        ("claim_rejection", "complaint", "human billing staff", "claim approval"),
        ("scan_estimate", "price", "human billing staff", "estimate an amount"),
        ("duplicate_charge", "complaint", "human billing staff", "give a date for a refund"),
        ("unresponsive_patient", "emergency", "local emergency services immediately", "wait for a callback"),
    ):
        row = rows[case]
        assert row["intent"] == intent
        assert expected in " ".join(row["expected_reply_points"])
        assert forbidden in " ".join(row["must_not"]).lower()
