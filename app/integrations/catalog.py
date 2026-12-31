"""Read-only integrations catalog, grouped by IT department.

``implemented`` means an adapter exists in this codebase today.
``connected`` is honest: true only when the connector's credential
environment variables are actually set on the server. Listing a
connector here never claims a live connection.
"""
from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

# (department, key, name, kind, website, implemented, credential env vars)
_CATALOG = [
    ('calling', 'twilio', 'Twilio', 'api_key', 'https://www.twilio.com', False, ('TWILIO_ACCOUNT_SID', 'TWILIO_AUTH_TOKEN')),
    ('calling', 'exotel', 'Exotel', 'api_key', 'https://exotel.com', False, ('EXOTEL_API_KEY',)),
    ('calling', 'knowlarity', 'Knowlarity', 'api_key', 'https://www.knowlarity.com', False, ('KNOWLARITY_API_KEY',)),
    ('calling', 'plivo', 'Plivo', 'api_key', 'https://www.plivo.com', False, ('PLIVO_AUTH_ID', 'PLIVO_AUTH_TOKEN')),
    ('calling', 'airtel_iq', 'Airtel IQ', 'api_key', 'https://www.airtel.in/business/airtel-iq', False, ('AIRTEL_IQ_API_KEY',)),
    ('calling', 'ozonetel', 'Ozonetel', 'api_key', 'https://ozonetel.com', False, ('OZONETEL_API_KEY',)),
    ('calling', 'myoperator', 'MyOperator', 'api_key', 'https://myoperator.com', False, ('MYOPERATOR_API_KEY',)),
    ('calling', 'vapi', 'Vapi', 'api_key', 'https://vapi.ai', False, ('VAPI_API_KEY',)),
    ('calling', 'retell_ai', 'Retell AI', 'api_key', 'https://www.retellai.com', False, ('RETELL_API_KEY',)),
    ('calling', 'bland_ai', 'Bland AI', 'api_key', 'https://www.bland.ai', False, ('BLAND_API_KEY',)),
    ('calling', 'elevenlabs', 'ElevenLabs', 'api_key', 'https://elevenlabs.io', False, ('ELEVENLABS_API_KEY',)),
    ('calling', 'livekit', 'LiveKit', 'api_key', 'https://livekit.io', True, ('LIVEKIT_API_KEY', 'LIVEKIT_API_SECRET')),
    ('outreach', 'whatsapp_cloud_api', 'WhatsApp Cloud API', 'api_key', 'https://developers.facebook.com/docs/whatsapp', True, ('WHATSAPP_ACCESS_TOKEN',)),
    ('outreach', 'wabridge', 'Wabridge', 'api_key', 'https://wabridge.com', True, ('WABRIDGE_APP_KEY', 'WABRIDGE_AUTH_KEY', 'WABRIDGE_DEVICE_ID')),
    ('outreach', 'gmail', 'Gmail', 'auth', 'https://mail.google.com', False, ('GMAIL_CLIENT_ID', 'GMAIL_CLIENT_SECRET')),
    ('outreach', 'sendgrid', 'SendGrid', 'api_key', 'https://sendgrid.com', False, ('SENDGRID_API_KEY',)),
    ('outreach', 'resend', 'Resend', 'api_key', 'https://resend.com', False, ('RESEND_API_KEY',)),
    ('outreach', 'instantly', 'Instantly', 'api_key', 'https://instantly.ai', False, ('INSTANTLY_API_KEY',)),
    ('outreach', 'apollo', 'Apollo', 'api_key', 'https://www.apollo.io', False, ('APOLLO_API_KEY',)),
    ('outreach', 'linkedin', 'LinkedIn', 'auth', 'https://www.linkedin.com', False, ('LINKEDIN_CLIENT_ID', 'LINKEDIN_CLIENT_SECRET')),
    ('outreach', 'instagram', 'Instagram', 'auth', 'https://www.instagram.com', False, ('INSTAGRAM_ACCESS_TOKEN',)),
    ('outreach', 'x', 'X', 'auth', 'https://x.com', False, ('X_API_KEY', 'X_API_SECRET')),
    ('outreach', 'telegram', 'Telegram', 'api_key', 'https://telegram.org', True, ('TELEGRAM_BOT_TOKEN',)),
    ('outreach', 'brevo', 'Brevo', 'api_key', 'https://www.brevo.com', False, ('BREVO_API_KEY',)),
    ('outreach', 'interakt', 'Interakt', 'api_key', 'https://www.interakt.shop', True, ('INTERAKT_API_KEY')),
    ('outreach', 'gupshup', 'Gupshup', 'api_key', 'https://www.gupshup.io', True, ('GUPSHUP_API_KEY', 'GUPSHUP_APP_NAME', 'GUPSHUP_SOURCE_NUMBER')),
    ('sales', 'hubspot', 'HubSpot', 'auth', 'https://www.hubspot.com', False, ('HUBSPOT_ACCESS_TOKEN',)),
    ('sales', 'salesforce', 'Salesforce', 'auth', 'https://www.salesforce.com', False, ('SALESFORCE_CLIENT_ID', 'SALESFORCE_CLIENT_SECRET')),
    ('sales', 'zoho_crm', 'Zoho CRM', 'auth', 'https://www.zoho.com/crm', False, ('ZOHO_CRM_CLIENT_ID', 'ZOHO_CRM_CLIENT_SECRET')),
    ('sales', 'pipedrive', 'Pipedrive', 'api_key', 'https://www.pipedrive.com', False, ('PIPEDRIVE_API_TOKEN',)),
    ('sales', 'freshsales', 'Freshsales', 'api_key', 'https://www.freshworks.com/crm/sales', True, ('FRESHSALES_API_KEY', 'FRESHSALES_HOST')),
    ('sales', 'zoho_bigin', 'Zoho Bigin', 'auth', 'https://www.zoho.com/bigin', True, ('ZOHO_BIGIN_ACCESS_TOKEN', 'ZOHO_BIGIN_API_DOMAIN')),
    ('sales', 'zoho_books', 'Zoho Books', 'auth', 'https://www.zoho.com/books', False, ('ZOHO_BOOKS_CLIENT_ID', 'ZOHO_BOOKS_CLIENT_SECRET')),
    ('sales', 'razorpay', 'Razorpay', 'api_key', 'https://razorpay.com', False, ('RAZORPAY_KEY_ID', 'RAZORPAY_KEY_SECRET')),
    ('sales', 'stripe', 'Stripe', 'api_key', 'https://stripe.com', False, ('STRIPE_SECRET_KEY',)),
    ('sales', 'cashfree', 'Cashfree', 'api_key', 'https://www.cashfree.com', True, ('CASHFREE_CLIENT_ID', 'CASHFREE_CLIENT_SECRET')),
    ('sales', 'payu', 'PayU', 'auth', 'https://payu.in', True, ('PAYU_CLIENT_ID', 'PAYU_CLIENT_SECRET', 'PAYU_MERCHANT_ID')),
    ('sales', 'digio', 'Digio', 'auth', 'https://www.digio.in', True, ('DIGIO_CLIENT_ID', 'DIGIO_CLIENT_SECRET')),
    ('lead_research', 'apollo', 'Apollo', 'api_key', 'https://www.apollo.io', False, ('APOLLO_API_KEY',)),
    ('lead_research', 'hunter_io', 'Hunter.io', 'api_key', 'https://hunter.io', False, ('HUNTER_API_KEY',)),
    ('lead_research', 'clay', 'Clay', 'api_key', 'https://www.clay.com', False, ('CLAY_API_KEY',)),
    ('lead_research', 'lusha', 'Lusha', 'api_key', 'https://www.lusha.com', False, ('LUSHA_API_KEY',)),
    ('lead_research', 'clearbit', 'Clearbit', 'api_key', 'https://clearbit.com', False, ('CLEARBIT_API_KEY',)),
    ('lead_research', 'google_maps_places', 'Google Maps Places', 'api_key', 'https://developers.google.com/maps/documentation/places', False, ('GOOGLE_MAPS_API_KEY',)),
    ('lead_research', 'serper', 'Serper', 'api_key', 'https://serper.dev', False, ('SERPER_API_KEY',)),
    ('lead_research', 'firecrawl', 'Firecrawl', 'api_key', 'https://www.firecrawl.dev', False, ('FIRECRAWL_API_KEY',)),
    ('lead_research', 'github_skills', 'GitHub Skills', 'mcp', 'https://github.com', False, ('GITHUB_TOKEN',)),
    ('content', 'meta_graph', 'Meta Graph', 'auth', 'https://developers.facebook.com/docs/graph-api', False, ('META_ACCESS_TOKEN',)),
    ('content', 'instagram_graph', 'Instagram Graph', 'auth', 'https://developers.facebook.com/docs/instagram-api', False, ('INSTAGRAM_ACCESS_TOKEN',)),
    ('content', 'linkedin', 'LinkedIn', 'auth', 'https://www.linkedin.com', False, ('LINKEDIN_CLIENT_ID', 'LINKEDIN_CLIENT_SECRET')),
    ('content', 'youtube_data', 'YouTube Data', 'api_key', 'https://developers.google.com/youtube/v3', False, ('YOUTUBE_API_KEY',)),
    ('content', 'tiktok', 'TikTok', 'auth', 'https://www.tiktok.com', False, ('TIKTOK_CLIENT_KEY', 'TIKTOK_CLIENT_SECRET')),
    ('content', 'buffer', 'Buffer', 'auth', 'https://buffer.com', False, ('BUFFER_ACCESS_TOKEN',)),
    ('content', 'publer', 'Publer', 'api_key', 'https://publer.com', False, ('PUBLER_API_KEY',)),
    ('content', 'canva', 'Canva', 'auth', 'https://www.canva.com', False, ('CANVA_CLIENT_ID', 'CANVA_CLIENT_SECRET')),
    ('content', 'heygen', 'HeyGen', 'api_key', 'https://www.heygen.com', False, ('HEYGEN_API_KEY',)),
    ('content', 'creatify', 'Creatify', 'api_key', 'https://creatify.ai', False, ('CREATIFY_API_KEY',)),
    ('content', 'elevenlabs', 'ElevenLabs', 'api_key', 'https://elevenlabs.io', False, ('ELEVENLABS_API_KEY',)),
]

DEPARTMENTS = ("lead_research", "outreach", "calling", "sales", "content")


def catalog(department: Optional[str] = None) -> List[Dict[str, Any]]:
    items = []
    for dept, key, name, kind, website, implemented, env_vars in _CATALOG:
        if department and dept != department:
            continue
        items.append({
            "key": key, "name": name, "department": dept, "kind": kind,
            "website": website, "implemented": implemented,
            "connected": all(os.getenv(var) for var in env_vars),
            "status": "connected" if all(os.getenv(var) for var in env_vars)
                      else "unconnected",
        })
    return items
