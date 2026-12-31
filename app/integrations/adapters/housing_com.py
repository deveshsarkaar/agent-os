"""Housing.com lead webhook: verify the delivery, map fields, dedupe."""

from ._portals import PortalLeadAdapter

_ACTION = "housing_com_ingest_lead"
_TOKEN = "HOUSING_COM_WEBHOOK_TOKEN"


class HousingComAdapter(PortalLeadAdapter):
    key = "housing_com"
    source = "Housing.com"
    action = _ACTION
    auth = (_TOKEN,)
    token_env = _TOKEN
    signature_env = "HOUSING_COM_WEBHOOK_SECRET"
    signature_header = "X-Housing-Signature"
    timestamp_header = "X-Housing-Timestamp"
    base_url = "https://housing.com"
    aliases = {
        "name": ("name", "full_name", "customer_name", "client_name"),
        "phone": (
            "phone",
            "mobile",
            "phone_number",
            "mobile_number",
            "contact_number",
        ),
        "email": ("email", "email_id", "lead_email"),
        "external_lead_id": ("lead_id", "query_id", "enquiry_id", "id"),
        "property_ref": ("property", "project", "project_name", "property_name"),
        "property_type": ("property_type", "category", "category_type"),
        "configuration": ("configuration", "bhk"),
        "locality": ("locality", "address", "area"),
        "city": ("city",),
        "budget": ("budget", "price", "budget_range"),
        "budget_min": ("min_price", "min_budget"),
        "budget_max": ("max_price", "max_budget"),
        "message": ("message", "notes", "remarks", "comment"),
        "received_at": ("lead_date", "created_at", "timestamp", "date"),
    }


ADAPTER = HousingComAdapter()
