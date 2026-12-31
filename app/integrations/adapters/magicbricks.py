"""MagicBricks lead delivery: URL parameters or JSON, verified and mapped."""

from ._portals import PortalLeadAdapter

_ACTION = "magicbricks_ingest_lead"
_TOKEN = "MAGICBRICKS_WEBHOOK_TOKEN"


class MagicBricksAdapter(PortalLeadAdapter):
    key = "magicbricks"
    source = "MagicBricks"
    action = _ACTION
    auth = (_TOKEN,)
    token_env = _TOKEN
    signature_env = "MAGICBRICKS_WEBHOOK_SECRET"
    signature_header = "X-MagicBricks-Signature"
    timestamp_header = "X-MagicBricks-Timestamp"
    base_url = "https://www.magicbricks.com"
    aliases = {
        "name": ("name", "lead_name", "customer_name", "contact_name"),
        "phone": ("mobile", "phone", "mobile_number", "contact_number"),
        "email": ("email", "email_id", "lead_email"),
        "external_lead_id": ("lead_id", "query_id", "enquiry_id", "id"),
        "property_ref": ("project", "property", "project_name", "property_name"),
        "property_type": ("property_type", "category", "category_type"),
        "configuration": ("bhk", "configuration"),
        "locality": ("locality", "address", "area"),
        "city": ("city",),
        "budget": ("budget", "price", "budget_range"),
        "budget_min": ("min_price", "min_budget"),
        "budget_max": ("max_price", "max_budget"),
        "message": ("message", "remarks", "comment", "query", "requirement"),
        "received_at": ("lead_date", "created_at", "timestamp", "date"),
    }


ADAPTER = MagicBricksAdapter()
