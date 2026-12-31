"""99acres lead webhook: verify the delivery, map fields, dedupe."""

from ._portals import PortalLeadAdapter

_ACTION = "ninety_nine_acres_ingest_lead"
_TOKEN = "NINETY_NINE_ACRES_WEBHOOK_TOKEN"


class NinetyNineAcresAdapter(PortalLeadAdapter):
    key = "ninety_nine_acres"
    source = "99acres"
    action = _ACTION
    auth = (_TOKEN,)
    token_env = _TOKEN
    signature_env = "NINETY_NINE_ACRES_WEBHOOK_SECRET"
    signature_header = "X-99acres-Signature"
    timestamp_header = "X-99acres-Timestamp"
    base_url = "https://www.99acres.com"
    aliases = {
        "name": ("name", "lead_name", "customer_name", "client_name"),
        "phone": ("phone", "mobile", "mobile_number", "lead_phone", "contact_number"),
        "email": ("email", "lead_email", "email_id"),
        "external_lead_id": ("lead_id", "query_id", "enquiry_id", "id"),
        "property_ref": ("property", "project", "project_name", "property_name"),
        "property_type": ("property_type", "category_type", "category"),
        "configuration": ("configuration", "bhk", "property_field"),
        "locality": ("locality", "address", "area"),
        "city": ("city",),
        "budget": ("budget", "price", "budget_range"),
        "budget_min": ("min_price", "min_budget"),
        "budget_max": ("max_price", "max_budget"),
        "message": ("notes", "message", "remarks", "comment", "about"),
        "received_at": ("lead_date", "created_at", "timestamp", "date"),
    }


ADAPTER = NinetyNineAcresAdapter()
