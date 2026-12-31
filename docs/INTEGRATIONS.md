# Integrations

Every provider the platform talks to lives in `app/integrations/adapters/`:
one module, one adapter class, one set of tools. This document says, for each
connector, which credential it needs, where that credential comes from, how to
check the connection is real, and what usually goes wrong.

Three things are true of every connector here:

* **Credentials are environment variables only.** No key is stored in the repo,
  the database or a log line. `configured()` checks that the variables are
  present - presence, not validity.
* **Every tool declares an approval class** - `read`, `write` or `paid` - in the
  adapter manifest, so a host can gate it without knowing the provider.
* **Nothing in this package sends on import.** Tools run only when a caller
  executes one, under the tenant's authority.

## How a connector is put together

| Piece | Where | What it does |
|---|---|---|
| Adapter | `app/integrations/adapters/<key>.py` | Holds the credential names, the base URL, the tools and the provider-specific request/response mapping. |
| Tools | `adapter.tools()` | Name, description and JSON input schema for each action. |
| Manifest | `app/integrations/adapters/manifest.py` | Adds the display name, auth kind, provider scopes and the approval class of every tool. |
| HTTP contract | `app/integrations/adapters/base.py` | Timeout, bounded retries, `Retry-After`, idempotency keys, no URL logging, JSON parsing, uniform errors. |
| Catalog | `app/integrations/catalog.py` | Which connectors exist, and whether their variables are set (`connected`). |
| Routes | `app/integrations/routes.py` | `GET /api/integrations`, `GET /api/integrations/manifests`, `GET /api/integrations/manifests/{key}`. |
| Webhooks | `app/integrations/webhook_security.py` | Signature, freshness and replay checks for providers that call us back. |

## Approval classes

| Class | Meaning | Examples |
|---|---|---|
| `read` | Returns provider data and changes nothing. | search, find, get, list |
| `write` | Creates or changes provider state, or sends a message the provider does not bill per unit. | create contact, post to a page, send a Telegram message |
| `paid` | Commits the tenant to a metered charge, or creates a payable instrument. | a call, an SMS, a WhatsApp template message, an avatar render, a payment link |

An adapter's own class is the highest class among its tools. A host that
exposes these tools must refuse `write` and `paid` actions without the tenant's
approval, and record an audit row when it allows one.

## Shared environment variables

These apply to every adapter and are read per call, so an operator can change them without a code change.

| Variable | Range | Default | Effect |
|---|---|---|---|
| `ADAPTER_HTTP_TIMEOUT_SECONDS` | 1-60 | 15 | Per-request timeout for every adapter call. Values outside the range fall back to the default. |
| `ADAPTER_RETRY_MAX_ATTEMPTS` | 1-5 | 3 | Total attempts for a retryable call (reads, and writes carrying an idempotency key). |
| `ADAPTER_RETRY_BASE_SECONDS` | 0-30 | 0.5 | First backoff delay; each later retry doubles it, with up to 25% jitter. |
| `ADAPTER_RETRY_MAX_SECONDS` | 0-120 | 8 | Ceiling for the exponential backoff. |
| `ADAPTER_RETRY_AFTER_MAX_SECONDS` | 0-300 | 60 | Ceiling for a provider's `Retry-After`, in seconds or as an HTTP date. |

## Verifying a connection

1. **Is the adapter registered?**
   `curl -s localhost:8000/api/integrations/manifests/<key> | jq '.manifest.approval_class'`
2. **Are the variables set?**
   `curl -s localhost:8000/api/integrations | jq '.integrations[] | select(.key=="<key>") | .connected'`
   `true` only means every credential variable is non-empty. It does not prove the
   key is valid.
3. **Does the provider accept it?**
   Run the sandbox smoke script for that connector -
   `python scripts/check_<key>.py`. It makes one real call when the credential is
   set and prints `SKIP` when it is not, and it never prints a secret.
   `python scripts/check_all.py` runs every connector's check and ends with a
   coverage line, `coverage: 43 adapters - 19 read, 5 local, 19 write-gated`,
   then `summary: N ok, N skipped, N failed`. A check either reads provider data,
   parses a sample webhook delivery locally, or - for a connector whose only
   tools write or spend - stays gated until `CHECK_ALLOW_WRITE=1` and the
   `CHECK_*` identifiers in `scripts/check_common.py` are set, so a plain run
   never sends a message or spends money.
4. **Does a webhook verify?** Send the provider's own test event (most dashboards
   have a "send test" button) and confirm a `202`/`200` and no
   `WebhookRejected` in the log.

## All connectors at a glance

A row marked `not declared` means the adapter exists but its manifest declaration is incomplete in this base, so its tools have no approval class yet: treat them as `write` and gate them until the declaration lands. `tests/test_integrations_manifest.py` tracks those gaps.

| Connector | Key | Department | Approval | Credentials | Tools |
|---|---|---|---|---|---|
| Cashfree | `cashfree` | sales | paid | `CASHFREE_CLIENT_ID`, `CASHFREE_CLIENT_SECRET` | 1 |
| Exotel | `exotel` | calling | paid | `EXOTEL_ACCOUNT_SID`, `EXOTEL_API_KEY`, `EXOTEL_API_TOKEN`, `EXOTEL_REGION` | 4 |
| Knowlarity | `knowlarity` | calling | paid | `KNOWLARITY_SR_API_KEY`, `KNOWLARITY_APPLICATION_ACCESS_KEY` | 1 |
| Plivo | `plivo` | calling | paid | `PLIVO_AUTH_ID`, `PLIVO_AUTH_TOKEN` | 1 |
| Retell AI | `retell` | calling | paid | `RETELL_API_KEY` | 1 |
| Twilio Programmable Voice | `twilio_voice` | calling | paid | `TWILIO_ACCOUNT_SID`, `TWILIO_API_KEY_SID`, `TWILIO_API_KEY_SECRET` | 1 |
| Vapi | `vapi` | calling | paid | `VAPI_API_KEY` | 6 |
| Buffer | `buffer` | content | write | `BUFFER_ACCESS_TOKEN` | 3 |
| Google Business Profile | `google_business` | content | write | `GOOGLE_BUSINESS_PROFILE_ACCESS_TOKEN` | 2 |
| HeyGen | `heygen` | content | paid | `HEYGEN_API_KEY` | 1 |
| Instagram Graph | `instagram_graph` | content | write | `INSTAGRAM_ACCESS_TOKEN` | 5 |
| LinkedIn | `linkedin` | content | write | `LINKEDIN_ACCESS_TOKEN` | 2 |
| Meta Graph | `meta_graph` | content | write | `META_ACCESS_TOKEN` | 1 |
| YouTube Data | `youtube_data` | content | write | `YOUTUBE_ACCESS_TOKEN` | 1 |
| Apollo | `apollo` | lead_research | read | `APOLLO_API_KEY` | 2 |
| Exa | `exa` | lead_research | read | `EXA_API_KEY` | 1 |
| Firecrawl | `firecrawl` | lead_research | read | `FIRECRAWL_API_KEY` | 2 |
| Google Ads | `google_ads` | lead_research | write | `GOOGLE_ADS_ACCESS_TOKEN` | 2 |
| Housing.com lead webhook | `housing_com` | lead_research | write | `HOUSING_COM_WEBHOOK_TOKEN` | 1 |
| Hunter.io | `hunter` | lead_research | read | `HUNTER_API_KEY` | 2 |
| MagicBricks lead webhook | `magicbricks` | lead_research | write | `MAGICBRICKS_WEBHOOK_TOKEN` | 1 |
| Meta lead ads | `meta_lead_ads` | lead_research | read | `META_LEAD_ACCESS_TOKEN` | 4 |
| NoBroker lead webhook | `nobroker` | lead_research | write | `NOBROKER_WEBHOOK_TOKEN` | 1 |
| 99acres lead webhook | `ninety_nine_acres` | lead_research | write | `NINETY_NINE_ACRES_WEBHOOK_TOKEN` | 1 |
| Serper | `serper` | lead_research | read | `SERPER_API_KEY` | 3 |
| Tavily | `tavily` | lead_research | read | `TAVILY_API_KEY` | 1 |
| Brevo | `brevo` | outreach | write | `BREVO_API_KEY` | 2 |
| Gupshup | `gupshup` | outreach | paid | `GUPSHUP_API_KEY`, `GUPSHUP_APP_NAME`, `GUPSHUP_SOURCE_NUMBER` | 1 |
| Interakt | `interakt` | outreach | paid | `INTERAKT_API_KEY` | 1 |
| MSG91 | `msg91` | outreach | paid | `MSG91_AUTH_KEY` | 2 |
| Resend | `resend` | outreach | write | `RESEND_API_KEY` | 2 |
| SendGrid | `sendgrid` | outreach | write | `SENDGRID_API_KEY` | 2 |
| SendGrid Inbound Parse | `sendgrid_inbound` | outreach | read | `SENDGRID_INBOUND_PARSE_TOKEN` | 1 |
| Slack | `slack` | outreach | write | `SLACK_BOT_TOKEN` | 2 |
| Telegram Bot API | `telegram` | outreach | write | `TELEGRAM_BOT_TOKEN` | 1 |
| Twilio Programmable Messaging | `twilio_sms` | outreach | paid | `TWILIO_ACCOUNT_SID`, `TWILIO_API_KEY_SID`, `TWILIO_API_KEY_SECRET` | 2 |
| Wabridge | `wabridge` | outreach | paid | `WABRIDGE_APP_KEY`, `WABRIDGE_AUTH_KEY`, `WABRIDGE_DEVICE_ID`, `WABRIDGE_TEMPLATE_ID` | 2 |
| WhatsApp Cloud API | `whatsapp_cloud` | outreach | paid | `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_ID` | 6 |
| Freshsales | `freshsales` | sales | write | `FRESHSALES_API_KEY`, `FRESHSALES_HOST` | 4 |
| Google Calendar | `google_calendar` | sales | write | `GOOGLE_CALENDAR_ACCESS_TOKEN` | 5 |
| HubSpot | `hubspot` | sales | write | `HUBSPOT_ACCESS_TOKEN` | 7 |
| PayU | `payu` | sales | paid | `PAYU_CLIENT_ID`, `PAYU_CLIENT_SECRET`, `PAYU_MERCHANT_ID` | 1 |
| Pipedrive | `pipedrive` | sales | write | `PIPEDRIVE_API_TOKEN` | 2 |
| Razorpay | `razorpay` | sales | paid | `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET` | 1 |
| Salesforce | `salesforce` | sales | write | `SALESFORCE_ACCESS_TOKEN`, `SALESFORCE_INSTANCE_URL` | 5 |
| Stripe | `stripe` | sales | paid | `STRIPE_SECRET_KEY` | 1 |
| Zoho Bigin | `zoho_bigin` | sales | write | `ZOHO_BIGIN_ACCESS_TOKEN`, `ZOHO_BIGIN_API_DOMAIN` | 4 |
| Zoho CRM | `zoho_crm` | sales | write | `ZOHO_CRM_ACCESS_TOKEN`, `ZOHO_CRM_API_DOMAIN` | 6 |

## Lead research

Finding and enriching leads, reading the web, and receiving portal enquiries.

### `apollo` - Apollo

| | |
|---|---|
| Department | lead_research |
| Base URL | `https://api.apollo.io` |
| Approval class | read |
| Credentials | `APOLLO_API_KEY` |
| Auth kind | api_key |

**Where to get it.** Apollo → Settings → API keys. People and company search need a paid Apollo plan.

**Verify.** `python scripts/check_apollo.py` when present (prints `SKIP` without credentials), otherwise call `apollo_people_search` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `apollo_people_search` | read | Search people by job title, location, or employer domain. No emails or phone numbers. |
| `apollo_company_search` | read | Search companies by name, headquarters location, or domain. Uses one credit per page. |

**Notes.** People search deliberately returns no emails or phone numbers. Company search spends one credit per page.

### `exa` - Exa

| | |
|---|---|
| Department | lead_research |
| Base URL | `https://api.exa.ai` |
| Approval class | read |
| Credentials | `EXA_API_KEY` |
| Auth kind | api_key |

**Where to get it.** exa.ai dashboard → API keys.

**Verify.** `python scripts/check_exa.py` when present (prints `SKIP` without credentials), otherwise call `exa_search` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `exa_search` | read | Search the web semantically with Exa's neural mode. |

**Notes.** Neural search; each call is metered by the number of results requested.

### `firecrawl` - Firecrawl

| | |
|---|---|
| Department | lead_research |
| Base URL | `https://api.firecrawl.dev` |
| Approval class | read |
| Credentials | `FIRECRAWL_API_KEY` |
| Auth kind | api_key |

**Where to get it.** Firecrawl dashboard → API keys.

**Verify.** `python scripts/check_firecrawl.py` when present (prints `SKIP` without credentials), otherwise call `firecrawl_scrape` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `firecrawl_scrape` | read | Return markdown from a public HTTP or HTTPS page. No login or private targets. |
| `firecrawl_search` | read | Search the public web for titles, URLs and descriptions using Firecrawl's standard lane. |

**Notes.** Scrape and search are billed per page and per result.

### `google_ads` - Google Ads

| | |
|---|---|
| Department | lead_research |
| Base URL | `https://datamanager.googleapis.com` |
| Approval class | write |
| Credentials | `GOOGLE_ADS_ACCESS_TOKEN` |
| Auth kind | oauth2_token |
| Provider scopes | `https://www.googleapis.com/auth/datamanager` |

**Where to get it.** Google Cloud OAuth client with the `https://www.googleapis.com/auth/datamanager` scope, plus Google Ads access to the customer id you ingest conversions into. For lead forms, the webhook URL you give Google Ads carries a `google_key` you choose per form; put the same value in `GOOGLE_ADS_LEAD_FORM_KEY`.

**Verify.** `python scripts/check_google_ads.py` when present (prints `SKIP` without credentials), otherwise call `google_ads_ingest_lead_conversion` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `google_ads_ingest_lead_form` | write | Verify and map one lead-form webhook delivery from Google Ads: checks google_key against GOOGLE_ADS_LEAD_FORM_KEY, reads user_column_data by column_id and flags a lead_id already delivered. Unknown fields are ignored, as Google asks. Sends no request. |
| `google_ads_ingest_lead_conversion` | write | Send one lead conversion to a Google Ads conversion action through the Data Manager API. Needs a click identifier or a hashed user identifier; the conversion action must accept uploaded clicks. Use validate_only to dry-run the request. |

**Lead forms.** Google Ads posts a lead as JSON with `lead_id`, `google_key` and a `user_column_data` list of `column_id` / `string_value` pairs. `google_ads_ingest_lead_form` refuses a delivery whose `google_key` is not the configured one, maps the column ids it knows (name, email, phone, city, region, postal code, property type, price range, bedrooms and more) onto the canonical lead, keeps any other column in `extra_columns`, and flags a `lead_id` it has already delivered as `duplicate: true`. `is_test` is carried through so a test lead is never followed up as real, and `gcl_id` is kept so the same lead can be uploaded as a conversion afterwards.

**Notes.** Since 2026-06-15 Google Ads accepts offline lead conversions only through the Data Manager API, not `ConversionUploadService.UploadClickConversions`. Google asks handlers to answer 200 for a lead they accepted, 4XX for a request that can never succeed and 5XX for a retryable failure; the route that calls this tool owns that status code.

### `housing_com` - Housing.com lead webhook

| | |
|---|---|
| Department | lead_research |
| Base URL | `https://housing.com` |
| Approval class | write |
| Credentials | `HOUSING_COM_WEBHOOK_TOKEN` |
| Auth kind | webhook_token |

**Where to get it.** A token you generate and hand to your Housing.com account manager, plus a signature secret you agree with them (`HOUSING_COM_WEBHOOK_SECRET`).

**Verify.** `python scripts/check_housing_com.py` when present (prints `SKIP` without credentials), otherwise call `housing_com_ingest_lead` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `housing_com_ingest_lead` | write | Verify and map one Housing.com lead webhook delivery onto the canonical lead record, with a stable dedupe key and a duplicate flag for a lead already delivered. |

**Signed deliveries.** Set `HOUSING_COM_WEBHOOK_SECRET` and pass the request `headers` and the exact `raw_body` to the tool. Every delivery must then carry `X-Housing-Signature: sha256=<hex>`, the HMAC-SHA256 of `"<X-Housing-Timestamp>.<raw body>"`. A missing or wrong signature, a timestamp more than five minutes old (or more than a minute ahead), and a signature already accepted are all refused as `PortalWebhookRejected` and no lead is created. Until the secret is set a token-only delivery is accepted and marked `signature_verified: false`, so signing is turned on deliberately rather than by accident.

**Notes.** Inbound only: this connector receives enquiries, it never calls Housing. A lead whose buyer and property already arrived is flagged `duplicate: true` instead of being counted twice.

### `hunter` - Hunter.io

| | |
|---|---|
| Department | lead_research |
| Base URL | `https://api.hunter.io` |
| Approval class | read |
| Credentials | `HUNTER_API_KEY` |
| Auth kind | api_key |

**Where to get it.** Hunter.io → Dashboard → API → API key.

**Verify.** `python scripts/check_hunter.py` when present (prints `SKIP` without credentials), otherwise call `hunter_email_finder` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `hunter_email_finder` | read | Find a professional email using first name, last name, and company domain. |
| `hunter_email_verifier` | read | Check deliverability without sending an email. See the provider's returned status. |

**Notes.** Every finder call spends a search credit; verification is cheaper than finding.

### `magicbricks` - MagicBricks lead webhook

| | |
|---|---|
| Department | lead_research |
| Base URL | `https://www.magicbricks.com` |
| Approval class | write |
| Credentials | `MAGICBRICKS_WEBHOOK_TOKEN` |
| Auth kind | webhook_token |

**Where to get it.** A token you generate and register with your MagicBricks relationship manager, plus a signature secret you agree with them (`MAGICBRICKS_WEBHOOK_SECRET`).

**Verify.** `python scripts/check_magicbricks.py` when present (prints `SKIP` without credentials), otherwise call `magicbricks_ingest_lead` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `magicbricks_ingest_lead` | write | Verify and map one MagicBricks lead webhook delivery onto the canonical lead record, with a stable dedupe key and a duplicate flag for a lead already delivered. |

**Signed deliveries.** Set `MAGICBRICKS_WEBHOOK_SECRET` and pass the request `headers` and the exact `raw_body` to the tool. Every delivery must then carry `X-MagicBricks-Signature: sha256=<hex>`, the HMAC-SHA256 of `"<X-MagicBricks-Timestamp>.<raw body>"`. A missing or wrong signature, a timestamp more than five minutes old (or more than a minute ahead), and a signature already accepted are all refused as `PortalWebhookRejected` and no lead is created. Until the secret is set a token-only delivery is accepted and marked `signature_verified: false`, so signing is turned on deliberately rather than by accident.

**Notes.** Inbound only. The delivery may arrive as URL parameters or as JSON; both are accepted, and the signature covers whichever body the portal sends. A lead whose buyer and property already arrived is flagged `duplicate: true` instead of being counted twice.

### `meta_lead_ads` - Meta lead ads

| | |
|---|---|
| Department | lead_research |
| Base URL | `https://graph.facebook.com` |
| Approval class | write |
| Credentials | `META_LEAD_ACCESS_TOKEN` |
| Auth kind | oauth2_token |
| Provider scopes | `leads_retrieval` |

**Where to get it.** Meta app → Page access token with leads access, plus a verify token you choose for the leadgen webhook (`META_LEAD_VERIFY_TOKEN`) and the app secret from App settings → Basic (`META_APP_SECRET`) that signs every delivery.

**Verify.** `python scripts/check_meta_lead_ads.py` when present (prints `SKIP` without credentials), otherwise call `meta_lead_ads_verify_webhook` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `meta_lead_ads_verify_webhook` | read | Check a leadgen webhook subscription handshake and return the challenge to echo. Compares the request's verify token with META_LEAD_VERIFY_TOKEN; sends no request. |
| `meta_lead_ads_parse_webhook` | read | Normalize a leadgen webhook payload into leads with a stable dedupe key. Parses locally and sends no request. |
| `meta_lead_ads_ingest_delivery` | write | Verify one leadgen webhook delivery against the app secret (X-Hub-Signature-256), then normalize its leads and flag any leadgen ID already seen. Refuses a stale or replayed delivery. Sends no request; use meta_lead_ads_get_lead to read the submitted fields. |
| `meta_lead_ads_get_lead` | read | Read one lead's submitted field data from Facebook by its leadgen ID. |

**Signed deliveries.** `meta_lead_ads_ingest_delivery` is the production path: pass the request `headers` and the exact `raw_body`, and it checks `X-Hub-Signature-256: sha256=<hex>` against `META_APP_SECRET` over those bytes before anything is read. A wrong signature, a stale delivery and a resent body are refused; a lead whose `leadgen_id` already arrived comes back with `duplicate: true` so a Meta retry never creates a second lead. Use `meta_lead_ads_parse_webhook` only for a payload a caller has already authenticated.

**Notes.** The app's webhook must be subscribed to the Page's `leadgen` field, and lead data can only be fetched while the token carries leads permission.

### `nobroker` - NoBroker lead webhook

| | |
|---|---|
| Department | lead_research |
| Base URL | `https://www.nobroker.in` |
| Approval class | write |
| Credentials | `NOBROKER_WEBHOOK_TOKEN` |
| Auth kind | webhook_token |

**Where to get it.** A token you generate and hand to your NoBroker account manager, who points the account's lead push at your webhook URL with it. NoBroker has no public lead API: enquiries reach you as a delivery the portal makes, not as a call you make.

**Verify.** `python scripts/check_nobroker.py` when present (prints `SKIP` without credentials), otherwise call `nobroker_ingest_lead` with a narrow payload and check a lead with a dedupe key comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `nobroker_ingest_lead` | write | Verify and map one NoBroker lead webhook delivery onto the canonical lead record, with a stable dedupe key. |

**Notes.** Inbound only. Both delivery shapes are read: the partner form that nests the contact under `buyer` and the requirement under `requirement`, and a flat body with `name`, `mobile`, `property` and `budget`. The token in the delivery is the only proof the enquiry came from NoBroker, so treat it like a password.

### `ninety_nine_acres` - 99acres lead webhook

| | |
|---|---|
| Department | lead_research |
| Base URL | `https://www.99acres.com` |
| Approval class | write |
| Credentials | `NINETY_NINE_ACRES_WEBHOOK_TOKEN` |
| Auth kind | webhook_token |

**Where to get it.** A token you generate and hand to your 99acres account manager, plus a signature secret you agree with them (`NINETY_NINE_ACRES_WEBHOOK_SECRET`).

**Verify.** `python scripts/check_ninety_nine_acres.py` when present (prints `SKIP` without credentials), otherwise call `ninety_nine_acres_ingest_lead` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `ninety_nine_acres_ingest_lead` | write | Verify and map one 99acres lead webhook delivery onto the canonical lead record, with a stable dedupe key and a duplicate flag for a lead already delivered. |

**Signed deliveries.** Set `NINETY_NINE_ACRES_WEBHOOK_SECRET` and pass the request `headers` and the exact `raw_body` to the tool. Every delivery must then carry `X-99acres-Signature: sha256=<hex>`, the HMAC-SHA256 of `"<X-99acres-Timestamp>.<raw body>"`. A missing or wrong signature, a timestamp more than five minutes old (or more than a minute ahead), and a signature already accepted are all refused as `PortalWebhookRejected` and no lead is created. Until the secret is set a token-only delivery is accepted and marked `signature_verified: false`, so signing is turned on deliberately rather than by accident.

**Notes.** Inbound only: this connector receives enquiries, it never calls 99acres. Each mapped lead carries `duplicate: true` when the same buyer and property have already arrived in this process, so a portal retry does not create a second enquiry.

### `serper` - Serper

| | |
|---|---|
| Department | lead_research |
| Base URL | `https://google.serper.dev` |
| Approval class | read |
| Credentials | `SERPER_API_KEY` |
| Auth kind | api_key |

**Where to get it.** serper.dev dashboard → API key.

**Verify.** `python scripts/check_serper.py` when present (prints `SKIP` without credentials), otherwise call `serper_search` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `serper_search` | read | Find Google web results for a query. |
| `serper_places` | read | Find local business and place results. Include a city in the query when relevant. |
| `serper_locality_keywords` | read | Collect Google keyword ideas for one locality: related searches, questions people ask, local businesses and ranking page titles. |

**Notes.** Each search is a credit. `serper_places` reads Google Maps results, so it needs a location-shaped query.

### `tavily` - Tavily

| | |
|---|---|
| Department | lead_research |
| Base URL | `https://api.tavily.com` |
| Approval class | read |
| Credentials | `TAVILY_API_KEY` |
| Auth kind | api_key |

**Where to get it.** tavily.com dashboard → API keys.

**Verify.** `python scripts/check_tavily.py` when present (prints `SKIP` without credentials), otherwise call `tavily_search` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `tavily_search` | read | Search public sources with Tavily using basic search depth. |

**Notes.** Search depth changes the cost per call.

## Outreach

Sending the message: WhatsApp, SMS, email and Telegram.

A property visit has three lifecycle messages: `confirmation` when the slot is booked, `reminder` shortly before it, and `no_show_recovery` when the lead did not turn up. `app/integrations/adapters/_visit_messages.py` owns that copy and the fixed five-value parameter order (lead name, property name, visit time, agent name, reschedule URL) every WhatsApp template is written against; the email adapters render the same content as subject, plain text and HTML. Visit times are always quoted in IST. WhatsApp Cloud also reports what happened to each send, which `whatsapp_cloud_parse_delivery_receipts` turns into delivery receipts.

### `brevo` - Brevo

| | |
|---|---|
| Department | outreach |
| Base URL | `https://api.brevo.com` |
| Approval class | write |
| Credentials | `BREVO_API_KEY` |
| Auth kind | api_key |

**Where to get it.** Brevo → SMTP & API → API keys (v3).

**Verify.** `python scripts/check_brevo.py` when present (prints `SKIP` without credentials), otherwise call `brevo_send_email` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `brevo_send_email` | write | Send one transactional email from a verified sender using Brevo. |
| `brevo_send_visit_email` | write | Send the site-visit email for a booked, upcoming or missed visit, with the same copy the WhatsApp templates use. |

**Notes.** The sender address or its domain must be validated in Brevo, or mail is rejected. `brevo_send_visit_email` sends one lead one visit message: a display name, a comma-separated list or an angle-bracket address is refused rather than guessed at.

### `msg91` - MSG91

| | |
|---|---|
| Department | outreach |
| Base URL | `https://control.msg91.com` |
| Approval class | paid |
| Credentials | `MSG91_AUTH_KEY` |
| Auth kind | api_key |

**Where to get it.** MSG91 dashboard → Settings → API keys; copy the auth key into `MSG91_AUTH_KEY`. The SMS template itself must be DLT-approved in the MSG91 console before its ID will send.

**Verify.** `python scripts/check_msg91.py` when present (prints `SKIP` without credentials), otherwise call `msg91_send_flow_sms` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `msg91_send_flow_sms` | paid | Send one DLT-approved SMS template to up to 100 recipients. |
| `msg91_add_dlt_template` | write | Register an SMS template on MSG91 with its DLT template ID and sender ID. |

**Notes.** Metered per message: one flow send bills every recipient in the batch (up to 100), so it is a `paid` tool and needs an approval grant through the MCP endpoint.


**DLT.** Indian carriers reject a send whose header is not the DLT-registered sender, so `msg91_send_flow_sms` takes an optional `sender` (the 6-character DLT header) when the flow leaves it open. `msg91_add_dlt_template` posts the template body, the sender ID, the template name and the DLT template ID from the DLT portal, and returns MSG91's template ID; the template still has to be approved at the carrier before a send will deliver.

### `resend` - Resend

| | |
|---|---|
| Department | outreach |
| Base URL | `https://api.resend.com` |
| Approval class | write |
| Credentials | `RESEND_API_KEY` |
| Auth kind | bearer_token |

**Where to get it.** Resend dashboard → API keys (a key can be limited to a single domain).

**Verify.** `python scripts/check_resend.py` when present (prints `SKIP` without credentials), otherwise call `resend_send_email` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `resend_send_email` | write | Send one email from a verified sender using Resend. |
| `resend_send_visit_email` | write | Send the site-visit email for a booked, upcoming or missed visit. The subject, plain text and HTML are built from the same content the WhatsApp templates use. |

**Notes.** The from-domain must be verified in Resend.

### `sendgrid` - SendGrid

| | |
|---|---|
| Department | outreach |
| Base URL | `https://api.sendgrid.com` |
| Approval class | write |
| Credentials | `SENDGRID_API_KEY` |
| Auth kind | bearer_token |

**Where to get it.** SendGrid → Settings → API Keys, with at least Mail Send permission.

**Verify.** `python scripts/check_sendgrid.py` when present (prints `SKIP` without credentials), otherwise call `sendgrid_send_email` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `sendgrid_send_email` | write | Submit one email from a verified sender using SendGrid. |
| `sendgrid_send_visit_email` | write | Send the site-visit email for a booked, upcoming or missed visit, with the same copy the WhatsApp templates use. |

**Notes.** Sender authentication (domain or single sender) must be verified before mail leaves. `sendgrid_send_visit_email` sends both parts (plain text and HTML) so the visit reads the same in either client, and refuses an address list rather than picking one recipient.

### `sendgrid_inbound` - SendGrid Inbound Parse

| | |
|---|---|
| Department | outreach |
| Base URL | `https://api.sendgrid.com` |
| Approval class | read |
| Credentials | `SENDGRID_INBOUND_PARSE_TOKEN` |
| Auth kind | webhook_token |

**Where to get it.** You choose this token: a long random string that appears both in the Inbound Parse destination URL and in the server environment. SendGrid sends nothing that identifies it, so the URL token is the whole credential.

**Verify.** `python scripts/check_sendgrid_inbound.py` checks the configured token against a sample delivery and prints `OK` or `SKIP`. It parses locally and sends no request.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `sendgrid_inbound_parse` | read | Verify a delivery's token and normalize sender, recipients, subject, text, html and attachment metadata. Parses locally; sends no request. |

**Notes.** Point the receiving domain's MX record at `mx.sendgrid.net` and set the destination URL under Settings > Inbound Parse. The base URL above only describes the provider; parsing never calls it, and attachment URLs are not fetched from here.

### `slack` - Slack

| | |
|---|---|
| Department | outreach |
| Base URL | `https://slack.com` |
| Approval class | write |
| Credentials | `SLACK_BOT_TOKEN` |
| Auth kind | bearer_token |
| Provider scopes | `chat:write`, `channels:read` |

**Where to get it.** api.slack.com/apps > Create New App > OAuth & Permissions: add the bot scopes `chat:write` and `channels:read`, install the app to the workspace and copy the Bot User OAuth Token.

**Verify.** `python scripts/check_slack.py` calls `conversations.list` with a limit of one and prints `OK` with the page cursor, or `SKIP` without the token.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `slack_post_message` | write | Post one message to a channel, optionally in a thread and with Block Kit blocks. |
| `slack_list_channels` | read | List the channels the bot's token can see, one page at a time. |

**Notes.** Slack answers a refused call with HTTP 200 and `ok: false`, so the adapter reads the body, not the status. The bot must be invited to a private channel before it can post there.

### `telegram` - Telegram Bot API

| | |
|---|---|
| Department | outreach |
| Base URL | `https://api.telegram.org` |
| Approval class | write |
| Credentials | `TELEGRAM_BOT_TOKEN` |
| Auth kind | api_key |

**Where to get it.** @BotFather → `/newbot` returns the bot token. When setting the webhook, pass a secret token and put the same value in `TELEGRAM_WEBHOOK_SECRET`.

**Verify.** `python scripts/check_telegram.py` when present (prints `SKIP` without credentials), otherwise call `telegram_send_message` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `telegram_send_message` | write | Send one text message to a chat the Telegram bot can access. |

**Notes.** A bot can only message a chat that has started it.

### `twilio_sms` - Twilio Programmable Messaging

| | |
|---|---|
| Department | outreach |
| Base URL | `https://api.twilio.com` |
| Approval class | paid |
| Credentials | `TWILIO_ACCOUNT_SID`, `TWILIO_API_KEY_SID`, `TWILIO_API_KEY_SECRET` |
| Auth kind | basic_auth |

**Where to get it.** Twilio Console > Account Info for the Account SID, and Account > API keys & tokens to create a Standard key: the key SID and secret authenticate the request, and the key can be revoked without rotating the account auth token.

**Verify.** `python scripts/check_twilio_sms.py` reads one existing message named by `CHECK_TWILIO_MESSAGE_SID` and never sends. Sending needs `CHECK_ALLOW_WRITE=1` and a destination, because every SMS is billed.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `twilio_sms_send_message` | paid | Send one SMS from a number or messaging service. |
| `twilio_sms_get_message` | read | Read one message: status, segments, price and error code. |

**Notes.** SMS is billed per segment, so a long body costs more than one message. Twilio has no idempotency key, so a send is attempted exactly once and is never retried automatically. Indian destinations need DLT registration and an approved sender.

### `wabridge` - Wabridge

| | |
|---|---|
| Department | outreach |
| Base URL | `https://web.wabridge.com` |
| Approval class | paid |
| Credentials | `WABRIDGE_APP_KEY`, `WABRIDGE_AUTH_KEY`, `WABRIDGE_DEVICE_ID`, `WABRIDGE_TEMPLATE_ID` |
| Auth kind | api_key |

**Where to get it.** Wabridge onboarding gives the app key, auth key and device ID. The template id is the approved template in the Wabridge panel.

**Verify.** `python scripts/check_wabridge.py` when present (prints `SKIP` without credentials), otherwise call `wabridge_send_text` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `wabridge_send_text` | write | Send WhatsApp text using the configured WA Bridge device and approved template. |
| `wabridge_send_visit_message` | paid | Send the approved WA Bridge site-visit template for a booked, upcoming or missed visit. The template takes five variables in this order: lead name, property name, visit time, agent name, reschedule URL. |

**Notes.** Template messages are the paid path. Free-form text only works inside the 24-hour customer window.

**Delivery receipts.** Wabridge documents no status callback for a sent message, and its send API answers with a message id only, so this adapter cannot report `delivered`, `read` or `failed` for a visit message. Delivery receipts come from `whatsapp_cloud_parse_delivery_receipts` when the number is on the Cloud API; on Wabridge, confirm delivery from the panel's message log.

### `whatsapp_cloud` - WhatsApp Cloud API

| | |
|---|---|
| Department | outreach |
| Base URL | `https://graph.facebook.com/v23.0` |
| Approval class | paid |
| Credentials | `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_ID` |
| Auth kind | bearer_token |
| Provider scopes | `whatsapp_business_messaging`, `whatsapp_business_management` |

**Where to get it.** Meta app → WhatsApp → API setup: the access token and the phone number ID. The app secret (App settings → Basic) verifies webhook signatures.

**Verify.** `python scripts/check_whatsapp_cloud.py` when present (prints `SKIP` without credentials), otherwise call `whatsapp_cloud_send_text` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `whatsapp_cloud_send_text` | write | Send free-form text within the WhatsApp customer service window. |
| `whatsapp_cloud_send_template` | paid | Send an approved WhatsApp message template for the selected language. |
| `whatsapp_cloud_send_visit_message` | paid | Send the approved site-visit template for a booked, upcoming or missed visit. The approved template must take five body parameters in this order: lead name, property name, visit time, agent name, reschedule URL. |
| `whatsapp_cloud_parse_delivery_receipts` | read | Verify a status callback and normalize it into delivery receipts. Parses locally and sends no request. |
| `whatsapp_cloud_list_templates` | read | List the account's message templates with review status, category and quality score. |
| `whatsapp_cloud_create_template` | write | Submit a new message template for Meta's review. |
| `whatsapp_cloud_parse_delivery_receipts` | read | Verify a status callback and normalize it into delivery receipts. Parses locally and sends no request. |

**Notes.** Free-form text only works inside the 24-hour customer window; outside it you need an approved template (`whatsapp_cloud_send_template`, `whatsapp_cloud_send_visit_message`, both paid). `WHATSAPP_TEMPLATE_LANGUAGE` defaults to `en`.

**Delivery receipts.** Subscribe the app's `messages` webhook field, then pass each delivery's raw body and its `X-Hub-Signature-256` header to `whatsapp_cloud_parse_delivery_receipts`. It verifies the signature with `WHATSAPP_APP_SECRET`, refuses a stale or replayed delivery, and returns one receipt per status with the message id, the state (`sent`, `delivered`, `read`, `failed`), the trigger time and, for a failure, the provider's error code. Give `whatsapp_cloud_send_visit_message` a `tracking_id` (the visit id) and the provider echoes it back as `biz_opaque_callback_data`, so a receipt names the visit it is about. A status of `played` is documented for voice messages only and is ignored here.

### `interakt` - Interakt

| | |
|---|---|
| Department | outreach |
| Base URL | `https://api.interakt.ai` |
| Approval class | paid |
| Credentials | `INTERAKT_API_KEY` |
| Auth kind | api_key |

**Where to get it.** Interakt dashboard -> Settings -> Developer Settings -> Secret Key. Public API access is not available on the Starter plan, and each plan caps requests per minute (300 on Growth, 600 on Advanced).

**Verify.** `python scripts/check_interakt.py` when present (prints `SKIP` without credentials), otherwise call `interakt_send_template` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `interakt_send_template` | paid | Send an approved Interakt WhatsApp template to one number. A template message is billed per message by WhatsApp. |

**Notes.** The API key is the whole credential and travels in an `Authorization: Basic` header, which is why the manifest calls it an `api_key`. The template must already be approved in the Interakt account. The response carries a message id and no delivery status: sent, delivered, read and failed arrive on Interakt's message webhooks. A `campaign_id` makes the send visible in the dashboard campaign analytics.

### `gupshup` - Gupshup

| | |
|---|---|
| Department | outreach |
| Base URL | `https://api.gupshup.io` |
| Approval class | paid |
| Credentials | `GUPSHUP_API_KEY`, `GUPSHUP_APP_NAME`, `GUPSHUP_SOURCE_NUMBER` |
| Auth kind | api_key |

**Where to get it.** Gupshup dashboard -> your WhatsApp app -> API key, plus the app name and the registered WhatsApp source number the app sends from.

**Verify.** `python scripts/check_gupshup.py` when present (prints `SKIP` without credentials), otherwise call `gupshup_send_template` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `gupshup_send_template` | paid | Send an approved Gupshup WhatsApp template to one number. A template message is billed per message by WhatsApp. |

**Notes.** Gupshup takes the key in its own `apikey` header and the whole message as one urlencoded form field holding JSON, so the adapter encodes it rather than sending JSON. A successful call only means the message was accepted: the response is `submitted` with a message id, and delivery arrives on the callback URL. The app name (`src.name`) and the source number are configuration, not secrets.

**Templates.** The two template tools work on the WhatsApp Business Account, so they need `WHATSAPP_BUSINESS_ACCOUNT_ID` (WhatsApp Manager, Account tools, Account info) in addition to the token. `whatsapp_cloud_create_template` submits a name, language, category (`UTILITY`, `MARKETING` or `AUTHENTICATION`) and Meta's component array; the template is not usable until Meta approves it, and `whatsapp_cloud_list_templates` reports `APPROVED`, `PENDING`, `REJECTED`, `PAUSED`, `DISABLED` or `IN_APPEAL` with the quality score and rejection reason. Visit templates are created once and then named through `WHATSAPP_VISIT_TEMPLATE_CONFIRMATION`, `..._REMINDER` and `..._NO_SHOW_RECOVERY`.

**Delivery receipts.** Subscribe the app's `messages` webhook field, then pass each delivery's raw body and its `X-Hub-Signature-256` header to `whatsapp_cloud_parse_delivery_receipts`. It verifies the signature with `WHATSAPP_APP_SECRET`, refuses a stale or replayed delivery, and returns one receipt per status with the message id, the state (`sent`, `delivered`, `read`, `failed`), the trigger time and, for a failure, the provider's error code. Give `whatsapp_cloud_send_visit_message` a `tracking_id` (the visit id) and the provider echoes it back as `biz_opaque_callback_data`, so a receipt names the visit it is about. A status of `played` is documented for voice messages only and is ignored here.

## Calling

Outbound voice: click-to-call, programmable calls and AI voice agents.

**Call events.** The providers that push call status callbacks (Vapi, Exotel) expose one more tool that verifies a delivery and maps it onto a canonical call event: the call with its status, disposition (`connected`, `no_answer`, `busy`, `voicemail`, `failed`, `in_progress` or `unknown`), direction, both numbers, times, duration and recording, the lead it belongs to, and the CRM activity a sync should record (`activity`, `outcome`, `suggested_lead_status`). `suggested_lead_status` is a canonical hint - `contacted`, `attempted`, `unreachable` - that a CRM adapter maps onto its own stages; it is never a provider picklist value. The tool takes the exact raw request body, so a signature over those bytes verifies, and `event_key` is stable per call and event, so a provider retry lands on the same event. A delivery the replay guard has already accepted is answered with `duplicate: true` instead of an error.

### `exotel` - Exotel

| | |
|---|---|
| Department | calling |
| Base URL | `https://api.exotel.com` |
| Approval class | paid |
| Credentials | `EXOTEL_ACCOUNT_SID`, `EXOTEL_API_KEY`, `EXOTEL_API_TOKEN`, `EXOTEL_REGION` |
| Auth kind | basic_auth |

**Where to get it.** Exotel dashboard → Settings → API credentials: Account SID, API key and API token. `EXOTEL_REGION` picks the regional host and must be `mumbai` (`https://api.in.exotel.com`) or `singapore` (`https://api.exotel.com`, the default).

**Verify.** `python scripts/check_exotel.py` when present (prints `SKIP` without credentials), otherwise call `exotel_connect_call` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `exotel_connect_call` | paid | Call an agent's number first, then dial and connect the customer's number. |
| `exotel_get_call` | read | Read one Exotel call: status, duration, price, recording and, with details, per-leg information. |
| `exotel_list_calls` | read | List Exotel call records for one DateCreated window, optionally filtered by status, page size or cursor. |
| `exotel_call_event` | read | Verify one Exotel voice status callback and map it onto the canonical call event: status, disposition, lead and CRM activity. |

**Notes.** `exotel_connect_call` is metered per call. A trial account can only dial numbers allowed on it, so a rejected call usually means the destination is not allowed yet. Pass `status_callback` to receive the status callback, `status_callback_json` for a JSON body instead of Exotel's default form encoding (both are accepted), `status_callback_events` to add the answered event, `custom_field` (128 characters) to carry a lead reference through, and `time_limit` for a maximum call duration. Exotel retries a callback up to twice, so a repeated delivery is acknowledged with `duplicate: true`. Callback times are account-local wall-clock time with no zone, and the canonical event keeps them as Exotel states them rather than guessing a zone.

### `knowlarity` - Knowlarity

| | |
|---|---|
| Department | calling |
| Base URL | `https://kpi.knowlarity.com` |
| Approval class | paid |
| Credentials | `KNOWLARITY_SR_API_KEY`, `KNOWLARITY_APPLICATION_ACCESS_KEY` |
| Auth kind | api_key |

**Where to get it.** Knowlarity SuperReceptionist panel → API/developer settings: SR API key and application access key.

**Verify.** `python scripts/check_knowlarity.py` when present (prints `SKIP` without credentials), otherwise call `knowlarity_make_call` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `knowlarity_make_call` | paid | Place a Knowlarity click-to-call between an agent and a customer. |

**Notes.** Click-to-Call only: it connects the agent's number and the customer's number; it does not play a recorded message. Metered per call.

### `plivo` - Plivo

| | |
|---|---|
| Department | calling |
| Base URL | `https://api.plivo.com` |
| Approval class | paid |
| Credentials | `PLIVO_AUTH_ID`, `PLIVO_AUTH_TOKEN` |
| Auth kind | basic_auth |

**Where to get it.** Plivo console → Account → Auth ID and Auth Token.

**Verify.** `python scripts/check_plivo.py` when present (prints `SKIP` without credentials), otherwise call `plivo_create_call` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `plivo_create_call` | paid | Place a Plivo call to one number. Plivo fetches instructions from the answer URL. |

**Notes.** The `from` number must be a Plivo number on the same account.

### `retell` - Retell AI

| | |
|---|---|
| Department | calling |
| Base URL | `https://api.retellai.com` |
| Approval class | paid |
| Credentials | `RETELL_API_KEY` |
| Auth kind | bearer_token |

**Where to get it.** Retell dashboard → API keys. A key is scoped to the workspace that owns the agent and the phone number.

**Verify.** `python scripts/check_retell.py` when present (prints `SKIP` without credentials), otherwise call `retell_create_phone_call` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `retell_create_phone_call` | paid | Place a Retell call using the agent bound to the caller's number, or an override agent. |

**Notes.** The agent, the from-number and any dynamic variables must already exist in Retell before a call is placed.

### `twilio_voice` - Twilio Programmable Voice

| | |
|---|---|
| Department | calling |
| Base URL | `https://api.twilio.com` |
| Approval class | paid |
| Credentials | `TWILIO_ACCOUNT_SID`, `TWILIO_API_KEY_SID`, `TWILIO_API_KEY_SECRET` |
| Auth kind | basic_auth |

**Where to get it.** Twilio Console → Account Info for the Account SID; Account → API keys & tokens to create an API Key SID/Secret pair.

**Verify.** `python scripts/check_twilio_voice.py` when present (prints `SKIP` without credentials), otherwise call `twilio_voice_create_call` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `twilio_voice_create_call` | paid | Place a Twilio call and read a message aloud using TwiML Say. |

**Notes.** Prefer an API key over the account auth token: it can be revoked on its own and its secret is shown once. Calls are built from inline TwiML, so no TwiML app or bin needs hosting.

### `vapi` - Vapi

| | |
|---|---|
| Department | calling |
| Base URL | `https://api.vapi.ai` |
| Approval class | paid |
| Credentials | `VAPI_API_KEY` |
| Auth kind | bearer_token |

**Where to get it.** Vapi dashboard → Organization settings → API keys.

**Verify.** `python scripts/check_vapi.py` when present (prints `SKIP` without credentials), otherwise call `vapi_create_call` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `vapi_create_call` | paid | Place a Vapi call using a saved Vapi assistant and Vapi phone-number ID. |
| `vapi_get_call` | read | Read one Vapi call by ID: status, ended reason, duration and cost. |
| `vapi_list_calls` | read | List this organization's Vapi calls, newest first, optionally filtered by assistant, phone number, call ID or a created/updated time window. |
| `vapi_update_call` | write | Set the reference name Vapi stores on a call, for example a lead or contact reference. |
| `vapi_delete_call` | write | Delete a Vapi call record by ID. |
| `vapi_call_event` | read | Verify one Vapi server-message delivery and map it onto the canonical call event: status, disposition, lead and CRM activity. |

**Notes.** `vapi_delete_call` deletes the call record, not just a tag. Calls are metered per minute. `vapi_create_call` can tag the call with a reference `name` and a `metadata` object such as `lead_id` and `crm_deal_id`; the adapter reads both back in `vapi_call_event`. Vapi sends an `end-of-call-report` for calls that never connect too, with empty conversation fields, and can deliver the same report twice: the second delivery is acknowledged with `duplicate: true`. `VAPI_WEBHOOK_SECRET` is the shared secret Vapi sends as `X-Vapi-Secret`, or the key of a custom HMAC credential whose signature arrives on `x-signature` with `x-timestamp`.

## Sales / CRM

CRM records, visit scheduling and payment links.

### `freshsales` - Freshsales

| | |
|---|---|
| Department | sales |
| Base URL | `https://myfreshworks.com` |
| Approval class | write |
| Credentials | `FRESHSALES_API_KEY`, `FRESHSALES_HOST` |
| Auth kind | api_key |

**Where to get it.** Freshsales → profile picture → Profile Settings → API Settings: copy **Your API key**, and the **Bundle alias** shown below it. `FRESHSALES_HOST` takes the host part of that alias only, for example `acme.myfreshworks.com`.

**Verify.** `python scripts/check_freshsales.py` when present (prints `SKIP` without credentials), otherwise call `freshsales_find_contact` with an address you know and check a contact ID comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `freshsales_create_contact` | write | Create a Freshsales contact from an email address or a mobile number. |
| `freshsales_find_contact` | read | Find contacts by exact email, mobile number or name; returns their IDs. |
| `freshsales_create_deal` | write | Create a deal with an amount and, optionally, a stage, close date and contact. |
| `freshsales_list_deal_stages` | read | List the deal stages configured in this Freshsales account, with pipeline IDs. |

**Notes.** Calls go to `https://<bundle alias>/crm/sales/api`, and the host must be a Freshworks domain, so a key cannot be pointed at another destination. Freshsales refuses a contact with no email and no mobile number, and the adapter rejects it before the request. The key acts as the user who created it, with that user's permissions; a find is an exact match, so a partial address returns nothing.

### `google_calendar` - Google Calendar

| | |
|---|---|
| Department | sales |
| Base URL | `https://www.googleapis.com/calendar/v3` |
| Approval class | write |
| Credentials | `GOOGLE_CALENDAR_ACCESS_TOKEN` |
| Auth kind | oauth2_token |
| Provider scopes | `https://www.googleapis.com/auth/calendar` |

**Where to get it.** Google Cloud OAuth client → access token with the `https://www.googleapis.com/auth/calendar` scope. `GOOGLE_CALENDAR_ID` selects the calendar (`primary` when unset) and `GOOGLE_CALENDAR_TIME_ZONE` the IANA zone (`Asia/Kolkata` when unset).

**Verify.** `python scripts/check_google_calendar.py` when present (prints `SKIP` without credentials), otherwise call `google_calendar_find_visit_slots` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `google_calendar_list_visit_events` | read | List the visits already on the calendar in a window, with their event IDs, so one can be rescheduled or cancelled. |
| `google_calendar_find_visit_slots` | read | List free visit slots in a window, from the calendar's busy blocks. |
| `google_calendar_create_visit_event` | write | Create a visit event with the lead as attendee and optional reminders. Pass an event ID of your own to make the create safe to retry. |
| `google_calendar_update_visit_event` | write | Move or edit an existing visit event, e.g. to reschedule it. With only the new start (or only the new end) the visit keeps its length. |
| `google_calendar_cancel_visit_event` | write | Cancel a visit event and notify its attendees. |

**Notes.** The adapter never stores or refreshes the token; the connector layer does. Push notifications carry no signature - the channel token is the only secret (`GOOGLE_CALENDAR_CHANNEL_TOKEN`).

The reschedule path is the documented one: `events.patch` replaces only the fields it is sent, so a caller that moves just the start would otherwise keep the old end and either shorten the visit or send an event that ends before it starts. When the caller supplies one boundary the adapter reads the event first (`fields=start,end`) and writes both, keeping the visit's length; an all-day event is refused because it has no time of day to move.

`google_calendar_create_visit_event` accepts an `event_id` of the caller's own choosing (Google's base32hex rule: lowercase `a`-`v` and digits, 5 to 1024 characters). Google answers a repeat of the same ID with a conflict instead of creating a second visit, which makes a retry after a timeout safe.

### `hubspot` - HubSpot

| | |
|---|---|
| Department | sales |
| Base URL | `https://api.hubapi.com` |
| Approval class | write |
| Credentials | `HUBSPOT_ACCESS_TOKEN` |
| Auth kind | bearer_token |
| Provider scopes | `crm.objects.contacts.write`, `crm.objects.deals.read`, `crm.objects.deals.write` |

**Where to get it.** HubSpot → Settings → Integrations → Private apps → create an app with the CRM scopes the tools need and copy its access token.

**Verify.** `python scripts/check_hubspot.py` when present (prints `SKIP` without credentials), otherwise call `hubspot_create_contact` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `hubspot_create_contact` | write | Create a HubSpot contact with a unique email. |
| `hubspot_update_contact` | write | Update supplied fields on an existing HubSpot contact by CRM ID. |
| `hubspot_create_deal_note` | write | Add a note to an existing HubSpot deal by CRM ID. |
| `hubspot_update_deal_stage` | write | Move an existing deal to a pipeline stage, by stage ID or by stage label. |
| `hubspot_find_deal` | read | Search deals by name text and return their IDs, stages and pipelines. |
| `hubspot_create_deal` | write | Create a deal, optionally in a given pipeline and stage. |
| `hubspot_update_lead_stage` | write | Write one canonical pipeline stage back to a HubSpot deal, using the stage IDs in `HUBSPOT_STAGE_MAP`. |

**Notes.** Private-app tokens are per-portal. The exact scopes each tool needs are listed in the manifest.

### `leadsquared` - LeadSquared

| | |
|---|---|
| Department | sales |
| Base URL | `https://api-in21.leadsquared.com` |
| Approval class | write |
| Credentials | `LEADSQUARED_ACCESS_KEY`, `LEADSQUARED_SECRET_KEY` |
| Auth kind | api_key |

**Where to get it.** LeadSquared → Settings → API and Webhooks → API keys; the access key and secret key are issued as a pair. Set `LEADSQUARED_API_HOST` only when the account lives on another regional host (the default is `https://api-in21.leadsquared.com`).

**Verify.** `python scripts/check_leadsquared.py` when present (prints `SKIP` without credentials), otherwise call `leadsquared_create_lead` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `leadsquared_create_lead` | write | Create a LeadSquared lead with an email or phone and optional contact fields. |
| `leadsquared_update_lead` | write | Update supplied fields on an existing LeadSquared lead by lead ID. |
| `leadsquared_get_lead` | read | Read one LeadSquared lead by lead ID. |
| `leadsquared_update_lead_stage` | write | Write one canonical pipeline stage back to a LeadSquared lead's Status, using the mapping in `LEADSQUARED_STAGE_MAP`. |

**Notes.** Lead IDs are LeadSquared's UUIDs: updates and lookups need the full UUID, not the display number.

### `leegality` - Leegality

| | |
|---|---|
| Department | sales |
| Base URL | `https://app1.leegality.com` |
| Approval class | paid |
| Credentials | `LEEGALITY_AUTH_TOKEN` |
| Auth kind | api_key |

**Where to get it.** Leegality → Settings → API token, plus a published eSign workflow profile ID. Sandbox accounts set `LEEGALITY_BASE_URL=https://sandbox.leegality.com`; production uses `https://app1.leegality.com`.

**Verify.** `python scripts/check_leegality.py` when present (prints `SKIP` without credentials), otherwise call `leegality_create_sign_request` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `leegality_create_sign_request` | paid | Send a PDF for eSigning through a published Leegality workflow. |
| `leegality_get_document_status` | read | Read the current status of one Leegality document by document ID. |

**Notes.** Metered per e-signing run, so the signing request is `paid`; `leegality_get_document_status` is read-only. v3 authenticates with `X-Auth-Token` only, so no bearer header is sent alongside it.


### `pipedrive` - Pipedrive

| | |
|---|---|
| Department | sales |
| Base URL | `https://api.pipedrive.com` |
| Approval class | write |
| Credentials | `PIPEDRIVE_API_TOKEN` |
| Auth kind | api_key |

**Where to get it.** Pipedrive → Personal preferences → API → personal API token.

**Verify.** `python scripts/check_pipedrive.py` when present (prints `SKIP` without credentials), otherwise call `pipedrive_create_person` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `pipedrive_create_person` | write | Create a person in Pipedrive with optional email and phone. |
| `pipedrive_create_deal` | write | Create a Pipedrive deal; specify currency when supplying a value. |

**Notes.** API v2; the token carries the creating user's permissions.

### `razorpay` - Razorpay

| | |
|---|---|
| Department | sales |
| Base URL | `https://api.razorpay.com` |
| Approval class | paid |
| Credentials | `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET` |
| Auth kind | basic_auth |

**Where to get it.** Razorpay dashboard → Account & Settings → API keys (key id + secret). The webhook secret is on the webhooks page.

**Verify.** `python scripts/check_razorpay.py` when present (prints `SKIP` without credentials), otherwise call `razorpay_create_payment_link` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `razorpay_create_payment_link` | paid | Create a Razorpay Standard Payment Link without sending it to a customer. |

**Notes.** A payment link is created without notifying the customer, so sending the link is a separate step. Creating one is a paid-class action because it creates a payable instrument.

### `salesforce` - Salesforce

| | |
|---|---|
| Department | sales |
| Base URL | `https://login.salesforce.com` |
| Approval class | write |
| Credentials | `SALESFORCE_ACCESS_TOKEN`, `SALESFORCE_INSTANCE_URL` |
| Auth kind | oauth2_token |
| Provider scopes | `api`, `refresh_token` |

**Where to get it.** Salesforce → Setup → App Manager → your connected app, or `sf org display` from a logged-in CLI. The connector needs `SALESFORCE_ACCESS_TOKEN` and `SALESFORCE_INSTANCE_URL`, the org's own `https://<org>.my.salesforce.com` instance.

**Verify.** `python scripts/check_salesforce.py` when present (prints `SKIP` without credentials), otherwise call `salesforce_create_lead` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `salesforce_create_lead` | write | Create a Salesforce lead with last name, company and optional contact fields. |
| `salesforce_update_lead` | write | Update supplied fields on an existing Salesforce lead by its record ID. |
| `salesforce_find_leads` | read | Find leads by exact email or phone and return their IDs and statuses. |
| `salesforce_update_lead_stage` | write | Write one canonical pipeline stage back to a Salesforce lead's Status, using the mapping in `SALESFORCE_STAGE_MAP`. |
| `salesforce_list_lead_stages` | read | List the lead Status values this org accepts, so the stage mapping can be configured from real values. |

**Notes.** The instance URL is validated against `*.my.salesforce.com`, `*.salesforce.com` and `*.force.com`, so a caller cannot point the token at another host. `SALESFORCE_API_VERSION` defaults to 62.0.

### `stripe` - Stripe

| | |
|---|---|
| Department | sales |
| Base URL | `https://api.stripe.com` |
| Approval class | paid |
| Credentials | `STRIPE_SECRET_KEY` |
| Auth kind | bearer_token |

**Where to get it.** Stripe dashboard → Developers → API keys (secret key). The webhook signing secret is under Developers → Webhooks.

**Verify.** `python scripts/check_stripe.py` when present (prints `SKIP` without credentials), otherwise call `stripe_create_payment_link` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `stripe_create_payment_link` | paid | Create a Stripe Payment Link from existing Prices without sending it to a customer. |

**Notes.** Only pre-existing Stripe Prices can be linked; creating prices is out of scope for this adapter.

### `zoho_bigin` - Zoho Bigin

| | |
|---|---|
| Department | sales |
| Base URL | `https://www.zohoapis.com` |
| Approval class | write |
| Credentials | `ZOHO_BIGIN_ACCESS_TOKEN`, `ZOHO_BIGIN_API_DOMAIN` |
| Auth kind | oauth2_token |
| Provider scopes | `ZohoBigin.modules.contacts.CREATE`, `ZohoBigin.modules.contacts.READ`, `ZohoBigin.modules.pipelines.CREATE`, `ZohoBigin.settings.fields.READ` |

**Where to get it.** Zoho API console → Self Client → generate a token with the Bigin scopes above. `ZOHO_BIGIN_API_DOMAIN` is the data-centre domain, e.g. `https://www.zohoapis.in` for India.

**Verify.** `python scripts/check_zoho_bigin.py` when present (prints `SKIP` without credentials), otherwise call `zoho_bigin_create_contact` with a narrow input and check a record ID comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `zoho_bigin_create_contact` | write | Create a contact in Zoho Bigin with last name and optional contact information. |
| `zoho_bigin_find_contact` | read | Find contacts by exact email or phone, or by last name prefix; returns IDs. |
| `zoho_bigin_create_pipeline_record` | write | Create a Bigin pipeline record (a deal) in an existing sub-pipeline and stage. |
| `zoho_bigin_list_pipeline_stages` | read | List the sub-pipelines and stage values configured in this Bigin account. |

**Notes.** Bigin renamed its Deals module to Pipelines in v2, and a pipeline record needs `Deal_Name`, `Sub_Pipeline` and `Stage`; read the valid values from `zoho_bigin_list_pipeline_stages` first. Automations are not triggered by these writes. Pre-issued access token only; Zoho tokens expire and the connector layer regenerates them.

### `zoho_crm` - Zoho CRM

| | |
|---|---|
| Department | sales |
| Base URL | `https://www.zohoapis.com` |
| Approval class | write |
| Credentials | `ZOHO_CRM_ACCESS_TOKEN`, `ZOHO_CRM_API_DOMAIN` |
| Auth kind | oauth2_token |
| Provider scopes | `ZohoCRM.modules.leads.CREATE`, `ZohoCRM.modules.deals.CREATE`, `ZohoCRM.modules.deals.UPDATE`, `ZohoCRM.modules.deals.READ`, `ZohoCRM.settings.fields.READ` |

**Where to get it.** Zoho API console → Self Client → generate a token with the CRM scopes. `ZOHO_CRM_API_DOMAIN` is the data-centre domain, e.g. `https://www.zohoapis.in` for India.

**Verify.** `python scripts/check_zoho_crm.py` when present (prints `SKIP` without credentials), otherwise call `zoho_crm_create_lead` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `zoho_crm_create_lead` | write | Create a lead in Zoho CRM with last name and optional contact information. |
| `zoho_crm_update_deal_stage` | write | Move an existing deal to another pipeline stage by its exact Zoho picklist value. |
| `zoho_crm_find_deal` | read | Find deals by name, phone, email or account name; returns IDs and stages. |
| `zoho_crm_create_deal` | write | Create a deal with an optional stage, amount, closing date and pipeline. |
| `zoho_crm_list_deal_stages` | read | List the deal stage picklist values configured in this Zoho CRM org. |
| `zoho_crm_update_lead_stage` | write | Write one canonical pipeline stage back to a Zoho CRM deal, using the picklist values in `ZOHO_CRM_STAGE_MAP`. |

**Notes.** Pre-issued access token only. Zoho tokens expire; the connector layer regenerates them.

### `cashfree` - Cashfree

| | |
|---|---|
| Department | sales |
| Base URL | `https://api.cashfree.com` |
| Approval class | paid |
| Credentials | `CASHFREE_CLIENT_ID`, `CASHFREE_CLIENT_SECRET` |
| Auth kind | api_key |

**Where to get it.** Cashfree dashboard -> Developers -> API keys, which shows the Client ID and Client secret this adapter reads. The sandbox keys work against `https://sandbox.cashfree.com`; the adapter is pinned to the production host, so a sandbox check needs the base URL overridden by the caller.

**Verify.** `python scripts/check_cashfree.py` when present (prints `SKIP` without credentials), otherwise call `cashfree_create_payment_link` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `cashfree_create_payment_link` | paid | Create a Cashfree payment link for a fixed amount without sending it to the customer. |

**Notes.** `x-api-version` is pinned in the module (2026-01-01, the current Payment Gateway version) because Cashfree rejects a call without it. `link_notify` is always off, so creating a link never messages the payer; sending the link is a separate step. When `reference_id` is given it becomes Cashfree's `link_id`, which Cashfree refuses to repeat, so a retried create cannot produce a second link.

### `payu` - PayU

| | |
|---|---|
| Department | sales |
| Base URL | `https://oneapi.payu.in` |
| Approval class | paid |
| Credentials | `PAYU_CLIENT_ID`, `PAYU_CLIENT_SECRET`, `PAYU_MERCHANT_ID` |
| Auth kind | oauth2_token |

**Where to get it.** PayU dashboard -> Developers -> Client ID & Client secret, on the same page as the merchant id. Payment Links use OAuth 2.0, not the hash-based auth of the older PayU APIs.

**Verify.** `python scripts/check_payu.py` when present (prints `SKIP` without credentials), otherwise call `payu_create_payment_link` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `payu_create_payment_link` | paid | Create a PayU payment link for a fixed amount. Delivery over email, SMS or WhatsApp happens only when the caller asks for it. |

**Notes.** The adapter exchanges the client credentials for a token on `accounts.payu.in` and caches it until a minute before it expires, so a run of links costs one token call. The token is a credential: it is redacted from logs like the secret it came from. `description` is required by PayU and `invoice_number` is what identifies the link afterwards, so the tool reports it as the reference. Delivery over email, SMS or WhatsApp is off unless the caller sets it in `notify`.

### `digio` - Digio

| | |
|---|---|
| Department | sales |
| Base URL | `https://api.digio.in` |
| Approval class | paid |
| Credentials | `DIGIO_CLIENT_ID`, `DIGIO_CLIENT_SECRET` |
| Auth kind | basic_auth |

**Where to get it.** Digio's developer console issues a client id and client secret, which the API takes as HTTP Basic credentials. The sandbox and production environments are separate, with their own keys and their own document ids.

**Verify.** `python scripts/check_digio.py` when present (prints `SKIP` without credentials), otherwise call `digio_create_esign_request` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `digio_create_esign_request` | paid | Send a PDF out for Digio eSign and return the Digio document id. Signing is metered per document by Digio. |

**Notes.** `file_data` is the PDF itself, base64-encoded, and the adapter rejects anything that does not decode to a PDF (`%PDF-`) before a request is made; the decoded size is capped at 5 MB. The document id the response carries (`DID...`) is what every later status, download and cancel call takes. Digio meters eSign per document, so creating a request is a `paid` action, and `notify_signers`/`send_sign_link` are on by default because a request nobody hears about cannot be signed.

## Content

Publishing and rendering: social posts, video renders, uploads.

### `buffer` - Buffer

| | |
|---|---|
| Department | content |
| Base URL | `https://api.buffer.com` |
| Approval class | write |
| Credentials | `BUFFER_ACCESS_TOKEN` |
| Auth kind | oauth2_token |

**Where to get it.** Buffer developer app → OAuth 2.0 access token for the Publish API.

**Verify.** `python scripts/check_buffer.py` when present (prints `SKIP` without credentials), otherwise call `buffer_create_update` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `buffer_create_update` | write | Create a text update for one Buffer channel, with explicit scheduling mode and type. Use mode customScheduled with due_at for an exact publish time. |
| `buffer_list_organizations` | read | List the Buffer organizations this API key can post for, with their IDs. |
| `buffer_list_channels` | read | List one organization's connected channels: id, network, name and whether the channel is connected, locked, paused, or able to publish automatically. |

**Notes.** The token is a static OAuth token; refreshing it belongs to the connector layer, not this adapter. Buffer takes every call as one GraphQL POST to `https://api.buffer.com`. Scheduling mode decides who owns the time: `addToQueue`, `shareNext` and `shareNow` leave it to Buffer, while `customScheduled` is the only mode that takes `due_at`, so the adapter requires a time for it and refuses one for the others instead of silently posting at Buffer's next slot. A refused post reports Buffer's own typed reason (`MutationError` and its subtypes, such as `LimitReachedError`); the top-level `errors` array is never echoed. A post needs a channel ID: read the organization with `buffer_list_organizations`, then its channels with `buffer_list_channels`. For a channel that only accepts reminders, check `hasActiveMemberDevice` and pass `schedulingType: notification`.

### `google_business` - Google Business Profile

| | |
|---|---|
| Department | content |
| Base URL | `https://mybusiness.googleapis.com` |
| Approval class | write |
| Credentials | `GOOGLE_BUSINESS_PROFILE_ACCESS_TOKEN` |
| Auth kind | oauth2_token |
| Provider scopes | `https://www.googleapis.com/auth/business.manage` |

**Where to get it.** Google Cloud project with the Business Profile API enabled, an OAuth consent screen, and an access token for an account that manages the location, carrying `https://www.googleapis.com/auth/business.manage`.

**Verify.** `python scripts/check_google_business.py` lists one review for `CHECK_GBP_ACCOUNT_ID` and `CHECK_GBP_LOCATION_ID`, and prints `SKIP` when either is unset.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `google_business_list_reviews` | read | List a verified location's reviews with its average rating and review count. |
| `google_business_reply_to_review` | write | Create or replace the public reply to one review on a verified location. |

**Notes.** A reply is published publicly under the business name, and `google_business_reply_to_review` replaces an existing reply rather than adding a second one. Only verified locations answer, and the account and location IDs are the numeric ones the Business Profile APIs use.

### `heygen` - HeyGen

| | |
|---|---|
| Department | content |
| Base URL | `https://api.heygen.com` |
| Approval class | paid |
| Credentials | `HEYGEN_API_KEY` |
| Auth kind | api_key |

**Where to get it.** HeyGen dashboard → Settings → API token.

**Verify.** `python scripts/check_heygen.py` when present (prints `SKIP` without credentials), otherwise call `heygen_create_avatar_video` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `heygen_create_avatar_video` | paid | Submit an avatar video render. Success confirms the render job, not a finished video. |

**Notes.** Rendering is asynchronous and metered: the tool returns a video id and the render completes later.

### `instagram_graph` - Instagram Graph

| | |
|---|---|
| Department | content |
| Base URL | `https://graph.facebook.com` |
| Approval class | write |
| Credentials | `INSTAGRAM_ACCESS_TOKEN` |
| Auth kind | oauth2_token |
| Provider scopes | `instagram_basic`, `instagram_content_publish`, `pages_read_engagement`, `pages_show_list` |

**Where to get it.** Meta app with the Instagram Graph API product, plus a long-lived token for an Instagram professional account linked to a Facebook Page.

**Verify.** `python scripts/check_instagram_graph.py` when present (prints `SKIP` without credentials), otherwise call `instagram_graph_create_media` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `instagram_graph_create_media` | write | Create an unpublished single-image or Reel container from a hosted HTTPS URL. |
| `instagram_graph_create_carousel` | write | Create an unpublished carousel container from two to twenty hosted HTTPS image URLs. Item containers are created first; publish the carousel container only once it is FINISHED. |
| `instagram_graph_get_media_status` | read | Read an Instagram container's status. Publish only when FINISHED. |
| `instagram_graph_publish_media` | write | Publish an existing Instagram container once its status is FINISHED. |
| `instagram_graph_get_publishing_limit` | read | Read how much of this account's 24-hour publishing quota is used. Publishing stops at the quota, so check it before a batch of listing posts. |

**Notes.** Publishing is two steps (create the container, then publish it), and only professional (business/creator) accounts can publish. An image post may carry `alt_text` (up to 1,000 characters); Meta does not accept it for Reels, so the adapter refuses it there. `instagram_graph_get_publishing_limit` returns `quota_usage` with the account's `quota_total` and `quota_duration` when Meta reports them - read the cap from there rather than hardcoding one, because Meta's own documents give more than one figure.

### `linkedin` - LinkedIn

| | |
|---|---|
| Department | content |
| Base URL | `https://api.linkedin.com` |
| Approval class | write |
| Credentials | `LINKEDIN_ACCESS_TOKEN` |
| Auth kind | oauth2_token |
| Provider scopes | `w_member_social`, `w_organization_social` |

**Where to get it.** LinkedIn developer app → OAuth 2.0 access token. `w_member_social` posts as the member; `w_organization_social` posts as a page the member administers.

**Verify.** `python scripts/check_linkedin.py` when present (prints `SKIP` without credentials), otherwise call `linkedin_create_post` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `linkedin_create_post` | write | Publish a public text-only LinkedIn post using a person or organization author URN. |
| `linkedin_create_article_post` | write | Publish a public LinkedIn post with an article card pointing at a listing page. LinkedIn does not scrape the page: send the title, and the description and thumbnail you want shown. |

**Notes.** The Posts API is versioned and member tokens last about 60 days.

### `meta_graph` - Meta Graph

| | |
|---|---|
| Department | content |
| Base URL | `https://graph.facebook.com` |
| Approval class | write |
| Credentials | `META_ACCESS_TOKEN` |
| Auth kind | oauth2_token |
| Provider scopes | `pages_manage_posts`, `pages_read_engagement` |

**Where to get it.** Meta app → Page access token for the Page you post as (Graph API Explorer, or a system-user token for anything long-lived).

**Verify.** `python scripts/check_meta_graph.py` when present (prints `SKIP` without credentials), otherwise call `meta_graph_publish_page_post` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `meta_graph_publish_page_post` | write | Publish a text post with an optional link to a Facebook Page now. |

**Notes.** A Page token derived from a user token expires with that user's session; a system-user token does not.

### `youtube_data` - YouTube Data

| | |
|---|---|
| Department | content |
| Base URL | `https://www.googleapis.com` |
| Approval class | write |
| Credentials | `YOUTUBE_ACCESS_TOKEN` |
| Auth kind | oauth2_token |
| Provider scopes | `https://www.googleapis.com/auth/youtube.upload` |

**Where to get it.** Google Cloud OAuth client → access token with the `https://www.googleapis.com/auth/youtube.upload` scope.

**Verify.** `python scripts/check_youtube_data.py` when present (prints `SKIP` without credentials), otherwise call `youtube_data_init_upload` with a narrow input and check a provider reference comes back.

**Tools.**

| Tool | Approval | What it does |
|---|---|---|
| `youtube_data_init_upload` | write | Open a YouTube resumable upload session with video metadata; does not upload or publish video. |

**Notes.** Metadata only: this starts a resumable upload session and returns the upload URL. The caller sends the bytes.

## Webhook verification

Providers that call us back are authenticated by signature, freshness and a replay guard before the payload is trusted. Raw request bytes are required: a re-serialized dict will not verify.

| Provider | Secret variable | What is checked |
|---|---|---|
| `whatsapp_cloud` | `WHATSAPP_APP_SECRET` | `X-Hub-Signature-256: sha256=<hex>` over the raw body; event time is `entry[].time`. |
| `meta_graph` | `META_APP_SECRET` | `X-Hub-Signature-256` over the raw body; event time is `entry[].time`. |
| `instagram_graph` | `INSTAGRAM_APP_SECRET` | `X-Hub-Signature-256` over the raw body; event time is `entry[].time`. |
| `telegram` | `TELEGRAM_WEBHOOK_SECRET` | `X-Telegram-Bot-Api-Secret-Token` equals the `secret_token` set on `setWebhook`; identity is `update_id`. |
| `razorpay` | `RAZORPAY_WEBHOOK_SECRET` | `X-Razorpay-Signature` (HMAC-SHA256 hex, no prefix) plus `X-Razorpay-Event-Id`. |
| `stripe` | `STRIPE_WEBHOOK_SECRET` | `Stripe-Signature: t=<unix>,v1=<hex>` over `"<t>.<body>"`; default tolerance 300s. |
| `google_calendar` | `GOOGLE_CALENDAR_CHANNEL_TOKEN` | No signature: the channel `token` echoed as `X-Goog-Channel-Token` is the only secret. |
| `exotel` | `EXOTEL_WEBHOOK_SECRET` | `X-Exotel-Signature`, accepted as a bare hex digest or `v=<unix>,d=<hex>`. |
| `vapi` | `VAPI_WEBHOOK_SECRET` | `X-Vapi-Secret` (legacy shared secret) or a custom HMAC credential configured per credential. |

## Connectors that are only planned

`app/integrations/catalog.py` lists connectors the platform plans to support, with the credential each one will need. Its `implemented` flag is not a reliable guide: several connectors now have adapters while the flag still says otherwise (for example `apollo`, `serper`, `sendgrid`, `hubspot` and `stripe`). The adapter list in this document is the source of truth for what can be called today; every other catalog entry is a plan, not a tool. `GET /api/integrations` still reports the flag as it stands.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `NotConfigured: <key>: not configured` | One or more credential variables is empty or whitespace. | Set every variable listed under that connector and restart the app. |
| `IntegrationError: <key>: HTTP 401` / `403` | The key is wrong, expired, revoked, or lacks the scope the tool needs. | Regenerate the key at the source named above; for OAuth connectors re-consent with the scopes in the manifest. |
| `IntegrationError: <key>: HTTP 404` | Wrong account, wrong region domain, or a provider id (page, phone number, price) that does not belong to this account. | Check the account-specific ids and any regional domain variable. |
| `IntegrationError: <key>: HTTP 429` | Provider rate limit. | The adapter already retries reads with backoff and honours `Retry-After`; if it persists, lower your call rate or raise the provider plan. Writes without an idempotency key are not retried by design. |
| `IntegrationError: <key>: HTTP 5xx` | Provider outage. | Reads retry automatically (bounded). A write that failed may or may not have landed - check the provider before retrying. |
| `IntegrationError: <key>: invalid JSON response` | The provider returned HTML (usually a login or error page) instead of JSON. | The credential or URL is wrong; check the base URL and key. |
| `IntegrationError: <key>: request failed` | DNS, TLS, timeout or an invalid URL. | Check egress from the server and `ADAPTER_HTTP_TIMEOUT_SECONDS`. |
| `connected: false` in `/api/integrations` | A credential variable is unset on the server running the app. | Set it there - not only in your shell - and restart. |
| A webhook returns `WebhookRejected` | Signature mismatch, a stale timestamp, or a replayed event id. | Check the webhook secret, the server clock, and that the raw body (not a parsed dict) is verified. |
| A WhatsApp template send is rejected | The template is not approved, the language code does not match, or the 24-hour window closed. | Use an approved template name and `WHATSAPP_TEMPLATE_LANGUAGE`; free-form text only inside the window. |
| Money moved twice | A write was retried by hand after a timeout. | Check the provider first. Pass an idempotency key so the adapter itself can retry safely. |

## Adding a connector

1. Add `app/integrations/adapters/<key>.py` with `key`, `department`, `auth`,
   `base_url`, `tools()` and `_execute()`, using `self.call()` so the shared
   timeout, retry and error contract applies.
2. Register it in `app/integrations/adapters/__init__.py`.
3. Declare its display name, auth kind, scopes and per-tool approval class in
   `manifest.py`; `build_manifest()` fails if the declaration drifts from the
   adapter's own tools.
4. Add the catalog entry in `catalog.py` with `implemented = True`.
5. Add `tests/test_integrations_<key>.py` with mocked HTTP: one success, one
   `NotConfigured`, one provider error.
6. Add `scripts/check_<key>.py` for a real sandbox call that skips without
   credentials.
7. Document it here: where the credential comes from, how to verify, what bites.
