"""NoBroker lead webhook: verify the delivery, map fields, dedupe."""

from typing import Any

from ._portals import PortalLeadAdapter

_ACTION = "nobroker_ingest_lead"
_TOKEN = "NOBROKER_WEBHOOK_TOKEN"

#: NoBroker's partner deliveries nest the buyer and the requirement; the flat
#: form is what an account manager's own webhook usually sends. Both are read.
_NESTED = ("buyer", "requirement")


class NoBrokerAdapter(PortalLeadAdapter):
    key = "nobroker"
    source = "NoBroker"
    action = _ACTION
    auth = (_TOKEN,)
    token_env = _TOKEN
    base_url = "https://www.nobroker.in"
    signature_env = "NOBROKER_WEBHOOK_SECRET"
    signature_header = "X-NoBroker-Signature"
    timestamp_header = "X-NoBroker-Timestamp"
    aliases = {
        "name": ("name", "buyer_name", "customer_name", "client_name", "full_name"),
        "phone": (
            "mobile",
            "phone",
            "phone_number",
            "mobile_number",
            "contact_number",
            "contact",
        ),
        "email": ("email", "email_id", "lead_email"),
        "external_lead_id": ("lead_id", "enquiry_id", "query_id", "nb_lead_id", "id"),
        "property_ref": (
            "property",
            "property_id",
            "project",
            "project_name",
            "property_name",
            "listing_id",
        ),
        "property_type": ("property_type", "category", "product"),
        "configuration": ("bhk", "configuration", "home_size"),
        "locality": ("locality", "area", "area_preference", "address"),
        "city": ("city",),
        "budget": ("budget", "price", "budget_range"),
        "budget_min": ("min_price", "min_budget", "budget_min"),
        "budget_max": ("max_price", "max_budget", "budget_max"),
        "message": ("message", "notes", "remarks", "comment", "requirement_detail"),
        "received_at": ("submitted_at", "lead_date", "created_at", "timestamp", "date"),
    }

    def _fields(self, params: dict) -> dict[str, Any]:
        fields = super()._fields(params)
        # The buyer and requirement objects carry the contact and the property
        # interest, so their keys join the flat view the aliases read.
        for wrapper in _NESTED:
            nested = fields.get(wrapper)
            if isinstance(nested, dict):
                for key, item in nested.items():
                    if isinstance(key, str) and key.strip():
                        fields.setdefault(key.strip().lower(), item)
        return fields


ADAPTER = NoBrokerAdapter()
