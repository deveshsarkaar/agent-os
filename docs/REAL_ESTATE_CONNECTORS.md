# Real-estate connectors: keys, checks and what each one does

One section per connector, grouped by where it sits in the real-estate flow. Each says the
environment variables it reads, where those keys come from, the command that proves the
connector works, and what it does for a real-estate team. Variable names only: no value
belongs in this file, in a commit, or in a log.

**Golden path** is the lead-to-booking chain: portal lead -> dedupe -> WhatsApp confirmation
-> call -> calendar visit -> reminder/no-show -> CRM stage -> payment link -> eSign.
`yes` means the connector is on the primary chain as the brief names it; `alternative` means
it does the same step for a tenant on that provider instead. Blank connectors support the
chain from the side: research, reputation, marketing, internal notification.

## Run the checks

```bash
python scripts/check_all.py        # every connector; prints OK / SKIP / FAIL and a coverage line
python scripts/check_<key>.py      # one connector
python scripts/check_adapters.py   # static check: registry, manifests, tools, no key needed
```

A missing key prints `SKIP <key>: missing <VARS>` and is not a failure, so the set is usable
with only some provider keys. A connector whose only tool creates provider state or spends
money is **write-gated**: its check sends nothing unless `CHECK_ALLOW_WRITE=1` is set.

| Connector | Group | Check | Golden path |
| --- | --- | --- | --- |
| `ninety_nine_acres` | Lead intake | local | yes |
| `magicbricks` | Lead intake | local |  |
| `housing_com` | Lead intake | local |  |
| `nobroker` | Lead intake | local | alternative |
| `meta_lead_ads` | Lead intake | local |  |
| `google_ads` | Lead intake | read |  |
| `sendgrid_inbound` | Lead intake | local |  |
| `whatsapp_cloud` | Contact and outreach | write | yes |
| `wabridge` | Contact and outreach | write | alternative |
| `interakt` | Contact and outreach | write | alternative |
| `gupshup` | Contact and outreach | write | alternative |
| `msg91` | Contact and outreach | write |  |
| `twilio_sms` | Contact and outreach | read |  |
| `twilio_voice` | Contact and outreach | write |  |
| `exotel` | Contact and outreach | read | yes |
| `vapi` | Contact and outreach | read | yes |
| `retell` | Contact and outreach | write |  |
| `plivo` | Contact and outreach | write |  |
| `knowlarity` | Contact and outreach | write |  |
| `resend` | Contact and outreach | write |  |
| `sendgrid` | Contact and outreach | write |  |
| `brevo` | Contact and outreach | write |  |
| `telegram` | Contact and outreach | write |  |
| `slack` | Contact and outreach | read |  |
| `google_calendar` | Visits and reputation | read | yes |
| `google_business` | Visits and reputation | read |  |
| `hubspot` | CRM and pipeline | read | yes |
| `zoho_crm` | CRM and pipeline | read | alternative |
| `salesforce` | CRM and pipeline | read | alternative |
| `leadsquared` | CRM and pipeline | read | alternative |
| `freshsales` | CRM and pipeline | read | alternative |
| `zoho_bigin` | CRM and pipeline | read | alternative |
| `pipedrive` | CRM and pipeline | write |  |
| `razorpay` | Money and paperwork | write | yes |
| `stripe` | Money and paperwork | write | alternative |
| `cashfree` | Money and paperwork | write | alternative |
| `payu` | Money and paperwork | write | alternative |
| `leegality` | Money and paperwork | read | yes |
| `digio` | Money and paperwork | write | alternative |
| `meta_graph` | Listings and marketing | write |  |
| `instagram_graph` | Listings and marketing | read |  |
| `linkedin` | Listings and marketing | write |  |
| `youtube_data` | Listings and marketing | write |  |
| `buffer` | Listings and marketing | write |  |
| `heygen` | Listings and marketing | write |  |
| `apollo` | Lead research and enrichment | read |  |
| `hunter` | Lead research and enrichment | read |  |
| `serper` | Lead research and enrichment | read |  |
| `firecrawl` | Lead research and enrichment | read |  |
| `tavily` | Lead research and enrichment | read |  |
| `exa` | Lead research and enrichment | read |  |

Check mode: `read` makes one read-only provider call, `local` parses locally and sends
nothing, `write` sends nothing until `CHECK_ALLOW_WRITE=1` is set with the `CHECK_*`
identifiers its spec names.

## Lead intake: portals, ads and inbound mail

### `ninety_nine_acres` - 99acres lead webhook

| | |
| --- | --- |
| Department | lead_research |
| Base URL | `https://www.99acres.com` |
| Required env | `NINETY_NINE_ACRES_WEBHOOK_TOKEN` |
| Check | `python scripts/check_ninety_nine_acres.py` (local) |
| Golden path | yes |

**Where the keys come from.** A token you generate and hand to your 99acres account manager, plus a signature secret you agree with them (`NINETY_NINE_ACRES_WEBHOOK_SECRET`).

**Real-estate use.** Receives 99acres buyer enquiries on the tenant's webhook and maps them onto the canonical lead (phone, budget, property, dedupe key) that every later step reads.

**Tools.** `ninety_nine_acres_ingest_lead`

### `magicbricks` - MagicBricks lead webhook

| | |
| --- | --- |
| Department | lead_research |
| Base URL | `https://www.magicbricks.com` |
| Required env | `MAGICBRICKS_WEBHOOK_TOKEN` |
| Check | `python scripts/check_magicbricks.py` (local) |
| Golden path | no |

**Where the keys come from.** A token you generate and register with your MagicBricks relationship manager, plus a signature secret you agree with them (`MAGICBRICKS_WEBHOOK_SECRET`).

**Real-estate use.** Same intake for MagicBricks, including its URL-parameter deliveries.

**Tools.** `magicbricks_ingest_lead`

### `housing_com` - Housing.com lead webhook

| | |
| --- | --- |
| Department | lead_research |
| Base URL | `https://housing.com` |
| Required env | `HOUSING_COM_WEBHOOK_TOKEN` |
| Check | `python scripts/check_housing_com.py` (local) |
| Golden path | no |

**Where the keys come from.** A token you generate and hand to your Housing.com account manager, plus a signature secret you agree with them (`HOUSING_COM_WEBHOOK_SECRET`).

**Real-estate use.** Same intake for Housing.com, including its nested payload shape.

**Tools.** `housing_com_ingest_lead`

### `nobroker` - NoBroker lead webhook

| | |
| --- | --- |
| Department | lead_research |
| Base URL | `https://www.nobroker.in` |
| Required env | `NOBROKER_WEBHOOK_TOKEN` |
| Check | `python scripts/check_nobroker.py` (local) |
| Golden path | alternative |

**Where the keys come from.** A token you generate and hand to your NoBroker account manager, who points the account's lead push at your webhook URL with it. NoBroker has no public lead API: enquiries reach you as a delivery the portal makes, not as a call you make.

**Real-estate use.** NoBroker enquiry intake on the same canonical lead shape as the other three portals, so a NoBroker lead dedupes and routes identically.

**Tools.** `nobroker_ingest_lead`

### `meta_lead_ads` - Meta lead ads

| | |
| --- | --- |
| Department | lead_research |
| Base URL | `https://graph.facebook.com` |
| Required env | `META_LEAD_ACCESS_TOKEN` |
| Optional env | `META_LEAD_VERIFY_TOKEN` |
| Check | `python scripts/check_meta_lead_ads.py` (local) |
| Golden path | no |

**Where the keys come from.** Meta app → Page access token with leads access, plus a verify token you choose for the leadgen webhook (`META_LEAD_VERIFY_TOKEN`) and the app secret from App settings → Basic (`META_APP_SECRET`) that signs every delivery.

**Real-estate use.** Takes Facebook/Instagram lead-ad submissions: verifies the signed leadgen webhook, normalizes the lead, flags a leadgen ID it has already delivered, and fetches the submitted fields by leadgen ID.

**Tools.** `meta_lead_ads_verify_webhook`, `meta_lead_ads_parse_webhook`, `meta_lead_ads_ingest_delivery`, `meta_lead_ads_get_lead`

### `google_ads` - Google Ads

| | |
| --- | --- |
| Department | lead_research |
| Base URL | `https://datamanager.googleapis.com` |
| Required env | `GOOGLE_ADS_ACCESS_TOKEN` |
| Check | `python scripts/check_google_ads.py` (read) |
| Golden path | no |

**Where the keys come from.** Google Cloud OAuth client with the `https://www.googleapis.com/auth/datamanager` scope, plus Google Ads access to the customer id you ingest conversions into. For lead forms, the webhook URL you give Google Ads carries a `google_key` you choose per form; put the same value in `GOOGLE_ADS_LEAD_FORM_KEY`.

**Real-estate use.** Imports Google Ads lead-form submissions and sends a lead back to Ads as an offline conversion once it is real, so ad spend is credited to the leads that became enquiries.

**Tools.** `google_ads_ingest_lead_form`, `google_ads_ingest_lead_conversion`

### `sendgrid_inbound` - SendGrid Inbound Parse

| | |
| --- | --- |
| Department | outreach |
| Base URL | `https://api.sendgrid.com` |
| Required env | `SENDGRID_INBOUND_PARSE_TOKEN` |
| Check | `python scripts/check_sendgrid_inbound.py` (local) |
| Golden path | no |

**Where the keys come from.** You choose this token: a long random string that appears both in the Inbound Parse destination URL and in the server environment. SendGrid sends nothing that identifies it, so the URL token is the whole credential.

**Real-estate use.** Reads replies to site-visit emails that SendGrid Inbound Parse forwards in, so a reply lands on the lead instead of an inbox.

**Tools.** `sendgrid_inbound_parse`

## Contact and outreach: WhatsApp, SMS, email, voice

### `whatsapp_cloud` - WhatsApp Cloud API

| | |
| --- | --- |
| Department | outreach |
| Base URL | `https://graph.facebook.com/v23.0` |
| Required env | `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_ID` |
| Optional env | `WHATSAPP_TEMPLATE_LANGUAGE` |
| Check | `python scripts/check_whatsapp_cloud.py` (write) |
| Golden path | yes |

**Where the keys come from.** Meta app → WhatsApp → API setup: the access token and the phone number ID. The app secret (App settings → Basic) verifies webhook signatures.

**Real-estate use.** Sends the buyer the site-visit confirmation, reminder and no-show message as approved templates, inside or outside the 24-hour window.

**Tools.** `whatsapp_cloud_send_text`, `whatsapp_cloud_send_template`, `whatsapp_cloud_send_visit_message`, `whatsapp_cloud_parse_delivery_receipts`, `whatsapp_cloud_list_templates`, `whatsapp_cloud_create_template`

### `wabridge` - Wabridge

| | |
| --- | --- |
| Department | outreach |
| Base URL | `https://web.wabridge.com` |
| Required env | `WABRIDGE_APP_KEY`, `WABRIDGE_AUTH_KEY`, `WABRIDGE_DEVICE_ID`, `WABRIDGE_TEMPLATE_ID` |
| Check | `python scripts/check_wabridge.py` (write) |
| Golden path | alternative |

**Where the keys come from.** Wabridge onboarding gives the app key, auth key and device ID. The template id is the approved template in the Wabridge panel.

**Real-estate use.** Alternative WhatsApp path through a WA Bridge device when the tenant runs WhatsApp on a phone number rather than the Cloud API.

**Tools.** `wabridge_send_text`, `wabridge_send_visit_message`

### `interakt` - Interakt

| | |
| --- | --- |
| Department | outreach |
| Base URL | `https://api.interakt.ai` |
| Required env | `INTERAKT_API_KEY` |
| Check | `python scripts/check_interakt.py` (write) |
| Golden path | alternative |

**Where the keys come from.** Interakt dashboard -> Settings -> Developer Settings -> Secret Key. Public API access is not available on the Starter plan, and each plan caps requests per minute (300 on Growth, 600 on Advanced).

**Real-estate use.** WhatsApp BSP route for visit confirmations and reminders, for tenants whose WhatsApp is billed through Interakt.

**Tools.** `interakt_send_template`

### `gupshup` - Gupshup

| | |
| --- | --- |
| Department | outreach |
| Base URL | `https://api.gupshup.io` |
| Required env | `GUPSHUP_API_KEY`, `GUPSHUP_APP_NAME`, `GUPSHUP_SOURCE_NUMBER` |
| Check | `python scripts/check_gupshup.py` (write) |
| Golden path | alternative |

**Where the keys come from.** Gupshup dashboard -> your WhatsApp app -> API key, plus the app name and the registered WhatsApp source number the app sends from.

**Real-estate use.** Second WhatsApp BSP route, same visit messages.

**Tools.** `gupshup_send_template`

### `msg91` - MSG91

| | |
| --- | --- |
| Department | outreach |
| Base URL | `https://control.msg91.com` |
| Required env | `MSG91_AUTH_KEY` |
| Check | `python scripts/check_msg91.py` (write) |
| Golden path | no |

**Where the keys come from.** MSG91 dashboard → Settings → API keys; copy the auth key into `MSG91_AUTH_KEY`. The SMS template itself must be DLT-approved in the MSG91 console before its ID will send.

**Real-estate use.** Sends the DLT-approved SMS flow (visit confirmation, reminder) to Indian numbers.

**Tools.** `msg91_send_flow_sms`, `msg91_add_dlt_template`

### `twilio_sms` - Twilio Programmable Messaging

| | |
| --- | --- |
| Department | outreach |
| Base URL | `https://api.twilio.com` |
| Required env | `TWILIO_ACCOUNT_SID`, `TWILIO_API_KEY_SID`, `TWILIO_API_KEY_SECRET` |
| Check | `python scripts/check_twilio_sms.py` (read) |
| Golden path | no |

**Where the keys come from.** Twilio Console > Account Info for the Account SID, and Account > API keys & tokens to create a Standard key: the key SID and secret authenticate the request, and the key can be revoked without rotating the account auth token.

**Real-estate use.** SMS through Twilio, for tenants whose SMS route is Twilio rather than MSG91.

**Tools.** `twilio_sms_send_message`, `twilio_sms_get_message`

### `twilio_voice` - Twilio Programmable Voice

| | |
| --- | --- |
| Department | calling |
| Base URL | `https://api.twilio.com` |
| Required env | `TWILIO_ACCOUNT_SID`, `TWILIO_API_KEY_SID`, `TWILIO_API_KEY_SECRET` |
| Check | `python scripts/check_twilio_voice.py` (write) |
| Golden path | no |

**Where the keys come from.** Twilio Console → Account Info for the Account SID; Account → API keys & tokens to create an API Key SID/Secret pair.

**Real-estate use.** Places the first click-to-call to a new lead and reads a short script aloud, before an agent or an AI caller picks up.

**Tools.** `twilio_voice_create_call`

### `exotel` - Exotel

| | |
| --- | --- |
| Department | calling |
| Base URL | `https://api.exotel.com` |
| Required env | `EXOTEL_ACCOUNT_SID`, `EXOTEL_API_KEY`, `EXOTEL_API_TOKEN`, `EXOTEL_REGION` |
| Check | `python scripts/check_exotel.py` (read) |
| Golden path | yes |

**Where the keys come from.** Exotel dashboard → Settings → API credentials: Account SID, API key and API token. `EXOTEL_REGION` picks the regional host and must be `mumbai` (`https://api.in.exotel.com`) or `singapore` (`https://api.exotel.com`, the default).

**Real-estate use.** Indian click-to-call: connects the agent's number to the buyer and returns the call record for the lead timeline.

**Tools.** `exotel_connect_call`, `exotel_get_call`, `exotel_list_calls`, `exotel_call_event`

### `vapi` - Vapi

| | |
| --- | --- |
| Department | calling |
| Base URL | `https://api.vapi.ai` |
| Required env | `VAPI_API_KEY` |
| Check | `python scripts/check_vapi.py` (read) |
| Golden path | yes |

**Where the keys come from.** Vapi dashboard → Organization settings → API keys.

**Real-estate use.** AI voice agent that calls the lead, qualifies budget and timing, and reports the call status and transcript back to the lead.

**Tools.** `vapi_create_call`, `vapi_get_call`, `vapi_list_calls`, `vapi_update_call`, `vapi_delete_call`, `vapi_call_event`

### `retell` - Retell AI

| | |
| --- | --- |
| Department | calling |
| Base URL | `https://api.retellai.com` |
| Required env | `RETELL_API_KEY` |
| Check | `python scripts/check_retell.py` (write) |
| Golden path | no |

**Where the keys come from.** Retell dashboard → API keys. A key is scoped to the workspace that owns the agent and the phone number.

**Real-estate use.** Second AI voice option, same role as Vapi: outbound qualification call with a status and cost record.

**Tools.** `retell_create_phone_call`

### `plivo` - Plivo

| | |
| --- | --- |
| Department | calling |
| Base URL | `https://api.plivo.com` |
| Required env | `PLIVO_AUTH_ID`, `PLIVO_AUTH_TOKEN` |
| Check | `python scripts/check_plivo.py` (write) |
| Golden path | no |

**Where the keys come from.** Plivo console → Account → Auth ID and Auth Token.

**Real-estate use.** Voice fallback route when the tenant's carrier is Plivo; the call is built from an answer URL.

**Tools.** `plivo_create_call`

### `knowlarity` - Knowlarity

| | |
| --- | --- |
| Department | calling |
| Base URL | `https://kpi.knowlarity.com` |
| Required env | `KNOWLARITY_SR_API_KEY`, `KNOWLARITY_APPLICATION_ACCESS_KEY` |
| Check | `python scripts/check_knowlarity.py` (write) |
| Golden path | no |

**Where the keys come from.** Knowlarity SuperReceptionist panel → API/developer settings: SR API key and application access key.

**Real-estate use.** Click-to-call on Knowlarity SuperReceptionist for Indian sales teams already on that panel.

**Tools.** `knowlarity_make_call`

### `resend` - Resend

| | |
| --- | --- |
| Department | outreach |
| Base URL | `https://api.resend.com` |
| Required env | `RESEND_API_KEY` |
| Check | `python scripts/check_resend.py` (write) |
| Golden path | no |

**Where the keys come from.** Resend dashboard → API keys (a key can be limited to a single domain).

**Real-estate use.** Sends the site-visit email and its reminder from a verified domain.

**Tools.** `resend_send_email`, `resend_send_visit_email`

### `sendgrid` - SendGrid

| | |
| --- | --- |
| Department | outreach |
| Base URL | `https://api.sendgrid.com` |
| Required env | `SENDGRID_API_KEY` |
| Check | `python scripts/check_sendgrid.py` (write) |
| Golden path | no |

**Where the keys come from.** SendGrid → Settings → API Keys, with at least Mail Send permission.

**Real-estate use.** Sends the same visit emails through SendGrid when that is the tenant's mail route.

**Tools.** `sendgrid_send_email`, `sendgrid_send_visit_email`

### `brevo` - Brevo

| | |
| --- | --- |
| Department | outreach |
| Base URL | `https://api.brevo.com` |
| Required env | `BREVO_API_KEY` |
| Check | `python scripts/check_brevo.py` (write) |
| Golden path | no |

**Where the keys come from.** Brevo → SMTP & API → API keys (v3).

**Real-estate use.** Sends visit email through Brevo, for tenants already on Brevo.

**Tools.** `brevo_send_email`, `brevo_send_visit_email`

### `telegram` - Telegram Bot API

| | |
| --- | --- |
| Department | outreach |
| Base URL | `https://api.telegram.org` |
| Required env | `TELEGRAM_BOT_TOKEN` |
| Check | `python scripts/check_telegram.py` (write) |
| Golden path | no |

**Where the keys come from.** @BotFather → `/newbot` returns the bot token. When setting the webhook, pass a secret token and put the same value in `TELEGRAM_WEBHOOK_SECRET`.

**Real-estate use.** Internal team channel: a new lead or a booked visit can be posted to the sales group.

**Tools.** `telegram_send_message`

### `slack` - Slack

| | |
| --- | --- |
| Department | outreach |
| Base URL | `https://slack.com` |
| Required env | `SLACK_BOT_TOKEN` |
| Check | `python scripts/check_slack.py` (read) |
| Golden path | no |

**Where the keys come from.** api.slack.com/apps > Create New App > OAuth & Permissions: add the bot scopes `chat:write` and `channels:read`, install the app to the workspace and copy the Bot User OAuth Token.

**Real-estate use.** The same internal notification on Slack, plus channel reads for the ops digest.

**Tools.** `slack_post_message`, `slack_list_channels`

## Visits and reputation

### `google_calendar` - Google Calendar

| | |
| --- | --- |
| Department | sales |
| Base URL | `https://www.googleapis.com/calendar/v3` |
| Required env | `GOOGLE_CALENDAR_ACCESS_TOKEN` |
| Optional env | `GOOGLE_CALENDAR_ID`, `GOOGLE_CALENDAR_TIME_ZONE` |
| Check | `python scripts/check_google_calendar.py` (read) |
| Golden path | yes |

**Where the keys come from.** Google Cloud OAuth client → access token with the `https://www.googleapis.com/auth/calendar` scope. `GOOGLE_CALENDAR_ID` selects the calendar (`primary` when unset) and `GOOGLE_CALENDAR_TIME_ZONE` the IANA zone (`Asia/Kolkata` when unset).

**Real-estate use.** Finds free visit slots, creates the visit event with the buyer as attendee, moves it on a reschedule and cancels it with notice.

**Tools.** `google_calendar_list_visit_events`, `google_calendar_find_visit_slots`, `google_calendar_create_visit_event`, `google_calendar_update_visit_event`, `google_calendar_cancel_visit_event`

### `google_business` - Google Business Profile

| | |
| --- | --- |
| Department | content |
| Base URL | `https://mybusiness.googleapis.com` |
| Required env | `GOOGLE_BUSINESS_PROFILE_ACCESS_TOKEN` |
| Check | `python scripts/check_google_business.py` (read) |
| Golden path | no |

**Where the keys come from.** Google Cloud project with the Business Profile API enabled, an OAuth consent screen, and an access token for an account that manages the location, carrying `https://www.googleapis.com/auth/business.manage`.

**Real-estate use.** Reads the tenant's Google Business Profile locations and reviews, so reputation work is grounded in the live profile.

**Tools.** `google_business_list_reviews`, `google_business_reply_to_review`, `google_business_get_review`, `google_business_delete_reply`

## CRM and pipeline

### `hubspot` - HubSpot

| | |
| --- | --- |
| Department | sales |
| Base URL | `https://api.hubapi.com` |
| Required env | `HUBSPOT_ACCESS_TOKEN` |
| Check | `python scripts/check_hubspot.py` (read) |
| Golden path | yes |

**Where the keys come from.** HubSpot → Settings → Integrations → Private apps → create an app with the CRM scopes the tools need and copy its access token.

**Real-estate use.** Writes the lead and its stage: create contact, move the deal stage, and attach visit notes.

**Tools.** `hubspot_create_contact`, `hubspot_update_contact`, `hubspot_create_deal_note`, `hubspot_update_deal_stage`, `hubspot_find_deal`, `hubspot_update_lead_stage`, `hubspot_create_deal`

### `zoho_crm` - Zoho CRM

| | |
| --- | --- |
| Department | sales |
| Base URL | `https://www.zohoapis.com` |
| Required env | `ZOHO_CRM_ACCESS_TOKEN`, `ZOHO_CRM_API_DOMAIN` |
| Check | `python scripts/check_zoho_crm.py` (read) |
| Golden path | alternative |

**Where the keys come from.** Zoho API console → Self Client → generate a token with the CRM scopes. `ZOHO_CRM_API_DOMAIN` is the data-centre domain, e.g. `https://www.zohoapis.in` for India.

**Real-estate use.** Zoho CRM equivalent: create the lead, move the deal stage, find the deal to update it.

**Tools.** `zoho_crm_create_lead`, `zoho_crm_update_deal_stage`, `zoho_crm_update_lead_stage`, `zoho_crm_find_deal`, `zoho_crm_create_deal`, `zoho_crm_list_deal_stages`

### `salesforce` - Salesforce

| | |
| --- | --- |
| Department | sales |
| Base URL | `https://login.salesforce.com` |
| Required env | `SALESFORCE_ACCESS_TOKEN`, `SALESFORCE_INSTANCE_URL` |
| Optional env | `SALESFORCE_API_VERSION` |
| Check | `python scripts/check_salesforce.py` (read) |
| Golden path | alternative |

**Where the keys come from.** Salesforce → Setup → App Manager → your connected app, or `sf org display` from a logged-in CLI. The connector needs `SALESFORCE_ACCESS_TOKEN` and `SALESFORCE_INSTANCE_URL`, the org's own `https://<org>.my.salesforce.com` instance.

**Real-estate use.** Salesforce lead create/update and lookup by email or phone.

**Tools.** `salesforce_create_lead`, `salesforce_update_lead`, `salesforce_find_leads`, `salesforce_update_lead_stage`, `salesforce_list_lead_stages`

### `leadsquared` - LeadSquared

| | |
| --- | --- |
| Department | sales |
| Base URL | `https://api-in21.leadsquared.com` |
| Required env | `LEADSQUARED_ACCESS_KEY`, `LEADSQUARED_SECRET_KEY` |
| Optional env | `LEADSQUARED_API_HOST` |
| Check | `python scripts/check_leadsquared.py` (read) |
| Golden path | alternative |

**Where the keys come from.** LeadSquared → Settings → API and Webhooks → API keys; the access key and secret key are issued as a pair. Set `LEADSQUARED_API_HOST` only when the account lives on another regional host (the default is `https://api-in21.leadsquared.com`).

**Real-estate use.** LeadSquared lead create, update and read, for Indian sales teams on LeadSquared.

**Tools.** `leadsquared_create_lead`, `leadsquared_update_lead`, `leadsquared_get_lead`, `leadsquared_update_lead_stage`

### `freshsales` - Freshsales

| | |
| --- | --- |
| Department | sales |
| Base URL | `https://myfreshworks.com` |
| Required env | `FRESHSALES_API_KEY`, `FRESHSALES_HOST` |
| Check | `python scripts/check_freshsales.py` (read) |
| Golden path | alternative |

**Where the keys come from.** Freshsales → profile picture → Profile Settings → API Settings: copy **Your API key**, and the **Bundle alias** shown below it. `FRESHSALES_HOST` takes the host part of that alias only, for example `acme.myfreshworks.com`.

**Real-estate use.** Lead and deal write-back on Freshsales: create or find the contact, create the deal, list the stage vocabulary.

**Tools.** `freshsales_create_contact`, `freshsales_find_contact`, `freshsales_create_deal`, `freshsales_list_deal_stages`

### `zoho_bigin` - Zoho Bigin

| | |
| --- | --- |
| Department | sales |
| Base URL | `https://www.zohoapis.com` |
| Required env | `ZOHO_BIGIN_ACCESS_TOKEN`, `ZOHO_BIGIN_API_DOMAIN` |
| Check | `python scripts/check_zoho_bigin.py` (read) |
| Golden path | alternative |

**Where the keys come from.** Zoho API console → Self Client → generate a token with the Bigin scopes above. `ZOHO_BIGIN_API_DOMAIN` is the data-centre domain, e.g. `https://www.zohoapis.in` for India.

**Real-estate use.** The same write-back for small teams on Zoho Bigin.

**Tools.** `zoho_bigin_create_contact`, `zoho_bigin_find_contact`, `zoho_bigin_create_pipeline_record`, `zoho_bigin_list_pipeline_stages`

### `pipedrive` - Pipedrive

| | |
| --- | --- |
| Department | sales |
| Base URL | `https://api.pipedrive.com` |
| Required env | `PIPEDRIVE_API_TOKEN` |
| Check | `python scripts/check_pipedrive.py` (write) |
| Golden path | no |

**Where the keys come from.** Pipedrive → Personal preferences → API → personal API token.

**Real-estate use.** Pipedrive person and deal create, for smaller teams.

**Tools.** `pipedrive_create_person`, `pipedrive_create_deal`

## Money and paperwork

### `razorpay` - Razorpay

| | |
| --- | --- |
| Department | sales |
| Base URL | `https://api.razorpay.com` |
| Required env | `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET` |
| Check | `python scripts/check_razorpay.py` (write) |
| Golden path | yes |

**Where the keys come from.** Razorpay dashboard → Account & Settings → API keys (key id + secret). The webhook secret is on the webhooks page.

**Real-estate use.** Creates the payment link for a booking or a paid lead, without sending it to the customer.

**Tools.** `razorpay_create_payment_link`

### `stripe` - Stripe

| | |
| --- | --- |
| Department | sales |
| Base URL | `https://api.stripe.com` |
| Required env | `STRIPE_SECRET_KEY` |
| Check | `python scripts/check_stripe.py` (write) |
| Golden path | alternative |

**Where the keys come from.** Stripe dashboard → Developers → API keys (secret key). The webhook signing secret is under Developers → Webhooks.

**Real-estate use.** Creates a Stripe payment link from an existing price, for tenants billing outside India.

**Tools.** `stripe_create_payment_link`

### `cashfree` - Cashfree

| | |
| --- | --- |
| Department | sales |
| Base URL | `https://api.cashfree.com` |
| Required env | `CASHFREE_CLIENT_ID`, `CASHFREE_CLIENT_SECRET` |
| Check | `python scripts/check_cashfree.py` (write) |
| Golden path | alternative |

**Where the keys come from.** Cashfree dashboard -> Developers -> API keys, which shows the Client ID and Client secret this adapter reads. The sandbox keys work against `https://sandbox.cashfree.com`; the adapter is pinned to the production host, so a sandbox check needs the base URL overridden by the caller.

**Real-estate use.** Creates the payment link for a booking or a paid lead on Cashfree, for tenants collecting in India.

**Tools.** `cashfree_create_payment_link`

### `payu` - PayU

| | |
| --- | --- |
| Department | sales |
| Base URL | `https://oneapi.payu.in` |
| Required env | `PAYU_CLIENT_ID`, `PAYU_CLIENT_SECRET`, `PAYU_MERCHANT_ID` |
| Check | `python scripts/check_payu.py` (write) |
| Golden path | alternative |

**Where the keys come from.** PayU dashboard -> Developers -> Client ID & Client secret, on the same page as the merchant id. Payment Links use OAuth 2.0, not the hash-based auth of the older PayU APIs.

**Real-estate use.** Payment link on PayU, for tenants already on PayU.

**Tools.** `payu_create_payment_link`

### `leegality` - Leegality

| | |
| --- | --- |
| Department | sales |
| Base URL | `https://app1.leegality.com` |
| Required env | `LEEGALITY_AUTH_TOKEN` |
| Optional env | `LEEGALITY_BASE_URL` |
| Check | `python scripts/check_leegality.py` (read) |
| Golden path | yes |

**Where the keys come from.** Leegality → Settings → API token, plus a published eSign workflow profile ID. Sandbox accounts set `LEEGALITY_BASE_URL=https://sandbox.leegality.com`; production uses `https://app1.leegality.com`.

**Real-estate use.** Sends the booking form or agreement for eSign and reads the document status back.

**Tools.** `leegality_create_sign_request`, `leegality_get_document_status`

### `digio` - Digio

| | |
| --- | --- |
| Department | sales |
| Base URL | `https://api.digio.in` |
| Required env | `DIGIO_CLIENT_ID`, `DIGIO_CLIENT_SECRET` |
| Check | `python scripts/check_digio.py` (write) |
| Golden path | alternative |

**Where the keys come from.** Digio's developer console issues a client id and client secret, which the API takes as HTTP Basic credentials. The sandbox and production environments are separate, with their own keys and their own document ids.

**Real-estate use.** Sends the booking form or agreement for eSign on Digio and reads the document status back.

**Tools.** `digio_create_esign_request`

## Listings and marketing

### `meta_graph` - Meta Graph

| | |
| --- | --- |
| Department | content |
| Base URL | `https://graph.facebook.com` |
| Required env | `META_ACCESS_TOKEN` |
| Check | `python scripts/check_meta_graph.py` (write) |
| Golden path | no |

**Where the keys come from.** Meta app → Page access token for the Page you post as (Graph API Explorer, or a system-user token for anything long-lived).

**Real-estate use.** Publishes the listing post to a Facebook Page.

**Tools.** `meta_graph_publish_page_post`

### `instagram_graph` - Instagram Graph

| | |
| --- | --- |
| Department | content |
| Base URL | `https://graph.facebook.com` |
| Required env | `INSTAGRAM_ACCESS_TOKEN` |
| Check | `python scripts/check_instagram_graph.py` (read) |
| Golden path | no |

**Where the keys come from.** Meta app with the Instagram Graph API product, plus a long-lived token for an Instagram professional account linked to a Facebook Page.

**Real-estate use.** Publishes a listing or reel to Instagram in the two-step container/publish flow.

**Tools.** `instagram_graph_create_media`, `instagram_graph_create_carousel`, `instagram_graph_get_media_status`, `instagram_graph_publish_media`, `instagram_graph_get_publishing_limit`

### `linkedin` - LinkedIn

| | |
| --- | --- |
| Department | content |
| Base URL | `https://api.linkedin.com` |
| Required env | `LINKEDIN_ACCESS_TOKEN` |
| Check | `python scripts/check_linkedin.py` (write) |
| Golden path | no |

**Where the keys come from.** LinkedIn developer app → OAuth 2.0 access token. `w_member_social` posts as the member; `w_organization_social` posts as a page the member administers.

**Real-estate use.** Publishes a text or article-card post for the tenant's LinkedIn presence.

**Tools.** `linkedin_create_post`, `linkedin_create_article_post`

### `youtube_data` - YouTube Data

| | |
| --- | --- |
| Department | content |
| Base URL | `https://www.googleapis.com` |
| Required env | `YOUTUBE_ACCESS_TOKEN` |
| Check | `python scripts/check_youtube_data.py` (write) |
| Golden path | no |

**Where the keys come from.** Google Cloud OAuth client → access token with the `https://www.googleapis.com/auth/youtube.upload` scope.

**Real-estate use.** Starts a video upload for a property walkthrough.

**Tools.** `youtube_data_init_upload`

### `buffer` - Buffer

| | |
| --- | --- |
| Department | content |
| Base URL | `https://api.buffer.com` |
| Required env | `BUFFER_ACCESS_TOKEN` |
| Check | `python scripts/check_buffer.py` (write) |
| Golden path | no |

**Where the keys come from.** Buffer developer app → OAuth 2.0 access token for the Publish API.

**Real-estate use.** Queues a listing update on a Buffer channel when the tenant schedules posts.

**Tools.** `buffer_create_update`, `buffer_list_organizations`, `buffer_list_channels`

### `heygen` - HeyGen

| | |
| --- | --- |
| Department | content |
| Base URL | `https://api.heygen.com` |
| Required env | `HEYGEN_API_KEY` |
| Check | `python scripts/check_heygen.py` (write) |
| Golden path | no |

**Where the keys come from.** HeyGen dashboard → Settings → API token.

**Real-estate use.** Renders an avatar video for a listing walkthrough; the render completes after the call returns.

**Tools.** `heygen_create_avatar_video`

## Lead research and enrichment

### `apollo` - Apollo

| | |
| --- | --- |
| Department | lead_research |
| Base URL | `https://api.apollo.io` |
| Required env | `APOLLO_API_KEY` |
| Check | `python scripts/check_apollo.py` (read) |
| Golden path | no |

**Where the keys come from.** Apollo → Settings → API keys. People and company search need a paid Apollo plan.

**Real-estate use.** Finds the broker's or buyer's company contacts for outreach lists.

**Tools.** `apollo_people_search`, `apollo_company_search`

### `hunter` - Hunter.io

| | |
| --- | --- |
| Department | lead_research |
| Base URL | `https://api.hunter.io` |
| Required env | `HUNTER_API_KEY` |
| Check | `python scripts/check_hunter.py` (read) |
| Golden path | no |

**Where the keys come from.** Hunter.io → Dashboard → API → API key.

**Real-estate use.** Finds and verifies email addresses for broker and buyer outreach.

**Tools.** `hunter_email_finder`, `hunter_email_verifier`

### `serper` - Serper

| | |
| --- | --- |
| Department | lead_research |
| Base URL | `https://google.serper.dev` |
| Required env | `SERPER_API_KEY` |
| Check | `python scripts/check_serper.py` (read) |
| Golden path | no |

**Where the keys come from.** serper.dev dashboard → API key.

**Real-estate use.** Google search, place and locality keyword data, used for locality research and ad keyword ideas.

**Tools.** `serper_search`, `serper_places`, `serper_locality_keywords`

### `firecrawl` - Firecrawl

| | |
| --- | --- |
| Department | lead_research |
| Base URL | `https://api.firecrawl.dev` |
| Required env | `FIRECRAWL_API_KEY` |
| Check | `python scripts/check_firecrawl.py` (read) |
| Golden path | no |

**Where the keys come from.** Firecrawl dashboard → API keys.

**Real-estate use.** Reads a public listing or project page into text for research.

**Tools.** `firecrawl_scrape`, `firecrawl_search`

### `tavily` - Tavily

| | |
| --- | --- |
| Department | lead_research |
| Base URL | `https://api.tavily.com` |
| Required env | `TAVILY_API_KEY` |
| Check | `python scripts/check_tavily.py` (read) |
| Golden path | no |

**Where the keys come from.** tavily.com dashboard → API keys.

**Real-estate use.** Search tuned for research answers, used in the same locality and competitor checks.

**Tools.** `tavily_search`

### `exa` - Exa

| | |
| --- | --- |
| Department | lead_research |
| Base URL | `https://api.exa.ai` |
| Required env | `EXA_API_KEY` |
| Check | `python scripts/check_exa.py` (read) |
| Golden path | no |

**Where the keys come from.** exa.ai dashboard → API keys.

**Real-estate use.** Semantic search over public sources for project and locality research.

**Tools.** `exa_search`

## What a missing key means

`python scripts/check_all.py` is the live answer: `SKIP <key>: missing <VARS>` names exactly
which variables that connector still needs, and the coverage line at the end counts how many
connectors are read-checked, parse locally, or are write-gated. Nothing in this document is a
substitute for that run: a connector listed here is shipped and checkable, not necessarily
configured for a given tenant.

## Adding a connector

1. Ship the adapter with its manifest entry, tools schema and contract test.
2. Add `scripts/check_<key>.py` and its spec in `scripts/check_common.py`.
3. Document it in `docs/INTEGRATIONS.md` (the operator reference).
4. Add a section here in the right group, with the env vars, where the keys come from, the
   check command and the real-estate use. `tests/test_integrations_realestate_connectors.py`
   fails until every adapter has a section and every credential variable is named in it.
