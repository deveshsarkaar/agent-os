"""Standalone provider adapters. Importing this registry does not activate tools.

A caller that exposes these tools must enforce tenant authority and approval
for outbound or paid actions. Credential presence is not a connectivity check.
"""
from .base import Adapter
from .apollo import ADAPTER as APOLLO
from .brevo import ADAPTER as BREVO
from .buffer import ADAPTER as BUFFER
from .cashfree import ADAPTER as CASHFREE
from .digio import ADAPTER as DIGIO
from .exa import ADAPTER as EXA
from .exotel import ADAPTER as EXOTEL
from .firecrawl import ADAPTER as FIRECRAWL
from .google_business import ADAPTER as GOOGLE_BUSINESS
from .freshsales import ADAPTER as FRESHSALES
from .google_ads import ADAPTER as GOOGLE_ADS
from .google_calendar import ADAPTER as GOOGLE_CALENDAR
from .gupshup import ADAPTER as GUPSHUP
from .heygen import ADAPTER as HEYGEN
from .hubspot import ADAPTER as HUBSPOT
from .housing_com import ADAPTER as HOUSING_COM
from .hunter import ADAPTER as HUNTER
from .instagram_graph import ADAPTER as INSTAGRAM_GRAPH
from .interakt import ADAPTER as INTERAKT
from .knowlarity import ADAPTER as KNOWLARITY
from .leadsquared import ADAPTER as LEADSQUARED
from .leegality import ADAPTER as LEEGALITY
from .linkedin import ADAPTER as LINKEDIN
from .magicbricks import ADAPTER as MAGICBRICKS
from .meta_graph import ADAPTER as META_GRAPH
from .meta_lead_ads import ADAPTER as META_LEAD_ADS
from .msg91 import ADAPTER as MSG91
from .ninety_nine_acres import ADAPTER as NINETY_NINE_ACRES
from .nobroker import ADAPTER as NOBROKER
from .payu import ADAPTER as PAYU
from .pipedrive import ADAPTER as PIPEDRIVE
from .plivo import ADAPTER as PLIVO
from .razorpay import ADAPTER as RAZORPAY
from .resend import ADAPTER as RESEND
from .salesforce import ADAPTER as SALESFORCE
from .retell import ADAPTER as RETELL
from .sendgrid import ADAPTER as SENDGRID
from .sendgrid_inbound import ADAPTER as SENDGRID_INBOUND
from .serper import ADAPTER as SERPER
from .slack import ADAPTER as SLACK
from .stripe import ADAPTER as STRIPE
from .tavily import ADAPTER as TAVILY
from .telegram import ADAPTER as TELEGRAM
from .twilio_sms import ADAPTER as TWILIO_SMS
from .twilio_voice import ADAPTER as TWILIO_VOICE
from .vapi import ADAPTER as VAPI
from .wabridge import ADAPTER as WABRIDGE
from .whatsapp_cloud import ADAPTER as WHATSAPP_CLOUD
from .youtube_data import ADAPTER as YOUTUBE_DATA
from .zoho_bigin import ADAPTER as ZOHO_BIGIN
from .zoho_crm import ADAPTER as ZOHO_CRM

__all__ = ["ALL_ADAPTERS", "get_adapter"]

ALL_ADAPTERS: list[Adapter] = [
    TWILIO_VOICE, TWILIO_SMS, EXOTEL, VAPI, RETELL, PLIVO, KNOWLARITY,
    RESEND, SENDGRID, SENDGRID_INBOUND, BREVO, TELEGRAM, WHATSAPP_CLOUD, WABRIDGE,
    SLACK, HUBSPOT, ZOHO_CRM, PIPEDRIVE, RAZORPAY, STRIPE, GOOGLE_CALENDAR,
    FRESHSALES, ZOHO_BIGIN,
    CASHFREE, PAYU,
    INTERAKT, GUPSHUP,
    DIGIO,
    APOLLO, HUNTER, SERPER, FIRECRAWL, TAVILY, EXA,
    NINETY_NINE_ACRES, MAGICBRICKS, HOUSING_COM, NOBROKER,
    META_GRAPH, META_LEAD_ADS, INSTAGRAM_GRAPH, LINKEDIN, YOUTUBE_DATA, BUFFER, HEYGEN,
    GOOGLE_ADS, SALESFORCE, LEADSQUARED, MSG91, LEEGALITY, GOOGLE_BUSINESS,
]
_BY_KEY = {adapter.key: adapter for adapter in ALL_ADAPTERS}


def get_adapter(key: str) -> Adapter | None:
    """Return the adapter registered under this exact key, or None."""
    return _BY_KEY.get(key)
