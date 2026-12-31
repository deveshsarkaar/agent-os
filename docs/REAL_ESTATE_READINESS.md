# Real-estate integration readiness

Generated from the registry at commit `b1d9eda` by running the smoke set on a machine with **no provider keys set**. Regenerate the table when an adapter is added: `tests/test_integrations_readiness.py` fails if this file and the registry disagree.

## How to read this

- **configured** - whether every credential variable the adapter declares is present on the machine that ran the check. `yes` means the variables are non-empty, not that the key is valid.
- **smoke** - what `scripts/check_<adapter>.py` does when the credentials are present: a `read-only call` to the provider, a `local parse` for a webhook receiver that has no callable endpoint, or `write-gated`, which runs nothing unless `CHECK_ALLOW_WRITE=1` and its `CHECK_*` identifiers are set because the only tool it has creates state or spends money.
- **missing env keys** - the names of the variables that are absent. This file never records a value.

## Today

- Adapter code: all 51 adapters import, register, declare a manifest, pass the contract matrix and have a smoke check.
- Live readiness: **none of them is live-ready yet on this machine**, because no provider key is set here. `python scripts/check_all.py` reports `0 ok, 51 skipped, 0 failed`.
- The moment a key is set, that adapter's check stops skipping and makes its real call, so the table below is the exact list of what is missing rather than a guess.

## The real-estate journey and who serves each step

| Step | Adapters | Status today |
| --- | --- | --- |
| Lead intake from a portal | `ninety_nine_acres`, `magicbricks`, `housing_com`, `nobroker` | waiting for keys |
| Lead intake from Meta and Google Ads | `meta_lead_ads`, `google_ads` | waiting for keys |
| Qualify and research the lead | `apollo`, `hunter`, `serper`, `firecrawl`, `tavily`, `exa` | waiting for keys |
| WhatsApp reply and visit confirmation | `whatsapp_cloud`, `wabridge`, `interakt`, `gupshup`, `msg91`, `twilio_sms`, `telegram`, `slack` | waiting for keys |
| Call the lead | `vapi`, `retell`, `exotel`, `plivo`, `knowlarity`, `twilio_voice` | waiting for keys |
| Book the site visit | `google_calendar` | waiting for keys |
| Email confirmation and reminders | `resend`, `sendgrid`, `sendgrid_inbound`, `brevo` | waiting for keys |
| CRM write-back | `hubspot`, `zoho_crm`, `pipedrive`, `salesforce`, `leadsquared`, `freshsales`, `zoho_bigin` | waiting for keys |
| Booking token and e-sign | `razorpay`, `stripe`, `cashfree`, `payu`, `digio`, `leegality` | waiting for keys |
| Reviews and listings | `google_business`, `instagram_graph`, `linkedin`, `meta_graph`, `youtube_data`, `buffer`, `heygen` | waiting for keys |

## Every adapter

| Adapter | Department | Configured | Smoke | Missing env keys |
| --- | --- | --- | --- | --- |
| `exotel` | calling | no | read-only call | `EXOTEL_ACCOUNT_SID`, `EXOTEL_API_KEY`, `EXOTEL_API_TOKEN`, `EXOTEL_REGION` |
| `knowlarity` | calling | no | write-gated | `KNOWLARITY_SR_API_KEY`, `KNOWLARITY_APPLICATION_ACCESS_KEY` |
| `plivo` | calling | no | write-gated | `PLIVO_AUTH_ID`, `PLIVO_AUTH_TOKEN` |
| `retell` | calling | no | write-gated | `RETELL_API_KEY` |
| `twilio_voice` | calling | no | write-gated | `TWILIO_ACCOUNT_SID`, `TWILIO_API_KEY_SID`, `TWILIO_API_KEY_SECRET` |
| `vapi` | calling | no | read-only call | `VAPI_API_KEY` |
| `buffer` | content | no | write-gated | `BUFFER_ACCESS_TOKEN` |
| `google_business` | content | no | read-only call | `GOOGLE_BUSINESS_PROFILE_ACCESS_TOKEN` |
| `heygen` | content | no | write-gated | `HEYGEN_API_KEY` |
| `instagram_graph` | content | no | read-only call | `INSTAGRAM_ACCESS_TOKEN` |
| `linkedin` | content | no | write-gated | `LINKEDIN_ACCESS_TOKEN` |
| `meta_graph` | content | no | write-gated | `META_ACCESS_TOKEN` |
| `youtube_data` | content | no | write-gated | `YOUTUBE_ACCESS_TOKEN` |
| `apollo` | lead_research | no | read-only call | `APOLLO_API_KEY` |
| `exa` | lead_research | no | read-only call | `EXA_API_KEY` |
| `firecrawl` | lead_research | no | read-only call | `FIRECRAWL_API_KEY` |
| `google_ads` | lead_research | no | read-only call | `GOOGLE_ADS_ACCESS_TOKEN` |
| `housing_com` | lead_research | no | local parse | `HOUSING_COM_WEBHOOK_TOKEN` |
| `hunter` | lead_research | no | read-only call | `HUNTER_API_KEY` |
| `magicbricks` | lead_research | no | local parse | `MAGICBRICKS_WEBHOOK_TOKEN` |
| `meta_lead_ads` | lead_research | no | local parse | `META_LEAD_ACCESS_TOKEN` |
| `ninety_nine_acres` | lead_research | no | local parse | `NINETY_NINE_ACRES_WEBHOOK_TOKEN` |
| `nobroker` | lead_research | no | local parse | `NOBROKER_WEBHOOK_TOKEN` |
| `serper` | lead_research | no | read-only call | `SERPER_API_KEY` |
| `tavily` | lead_research | no | read-only call | `TAVILY_API_KEY` |
| `brevo` | outreach | no | write-gated | `BREVO_API_KEY` |
| `gupshup` | outreach | no | write-gated | `GUPSHUP_API_KEY`, `GUPSHUP_APP_NAME`, `GUPSHUP_SOURCE_NUMBER` |
| `interakt` | outreach | no | write-gated | `INTERAKT_API_KEY` |
| `msg91` | outreach | no | write-gated | `MSG91_AUTH_KEY` |
| `resend` | outreach | no | write-gated | `RESEND_API_KEY` |
| `sendgrid` | outreach | no | write-gated | `SENDGRID_API_KEY` |
| `sendgrid_inbound` | outreach | no | local parse | `SENDGRID_INBOUND_PARSE_TOKEN` |
| `slack` | outreach | no | read-only call | `SLACK_BOT_TOKEN` |
| `telegram` | outreach | no | write-gated | `TELEGRAM_BOT_TOKEN` |
| `twilio_sms` | outreach | no | read-only call | `TWILIO_ACCOUNT_SID`, `TWILIO_API_KEY_SID`, `TWILIO_API_KEY_SECRET` |
| `wabridge` | outreach | no | write-gated | `WABRIDGE_APP_KEY`, `WABRIDGE_AUTH_KEY`, `WABRIDGE_DEVICE_ID`, `WABRIDGE_TEMPLATE_ID` |
| `whatsapp_cloud` | outreach | no | write-gated | `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_ID` |
| `cashfree` | sales | no | write-gated | `CASHFREE_CLIENT_ID`, `CASHFREE_CLIENT_SECRET` |
| `digio` | sales | no | write-gated | `DIGIO_CLIENT_ID`, `DIGIO_CLIENT_SECRET` |
| `freshsales` | sales | no | read-only call | `FRESHSALES_API_KEY`, `FRESHSALES_HOST` |
| `google_calendar` | sales | no | read-only call | `GOOGLE_CALENDAR_ACCESS_TOKEN` |
| `hubspot` | sales | no | read-only call | `HUBSPOT_ACCESS_TOKEN` |
| `leadsquared` | sales | no | read-only call | `LEADSQUARED_ACCESS_KEY`, `LEADSQUARED_SECRET_KEY` |
| `leegality` | sales | no | read-only call | `LEEGALITY_AUTH_TOKEN` |
| `payu` | sales | no | write-gated | `PAYU_CLIENT_ID`, `PAYU_CLIENT_SECRET`, `PAYU_MERCHANT_ID` |
| `pipedrive` | sales | no | write-gated | `PIPEDRIVE_API_TOKEN` |
| `razorpay` | sales | no | write-gated | `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET` |
| `salesforce` | sales | no | read-only call | `SALESFORCE_ACCESS_TOKEN`, `SALESFORCE_INSTANCE_URL` |
| `stripe` | sales | no | write-gated | `STRIPE_SECRET_KEY` |
| `zoho_bigin` | sales | no | read-only call | `ZOHO_BIGIN_ACCESS_TOKEN`, `ZOHO_BIGIN_API_DOMAIN` |
| `zoho_crm` | sales | no | read-only call | `ZOHO_CRM_ACCESS_TOKEN`, `ZOHO_CRM_API_DOMAIN` |

## What is needed to move a row to live-ready

1. Set that adapter's variables in the server environment (never in the repository).
2. Run `python scripts/check_<adapter>.py`. A `SKIP` turns into `OK <key>: <tool> -> <reference>` with a real provider reference, or `FAIL <key>: <error>` with the provider's status.
3. For a write-gated adapter, run it once with `CHECK_ALLOW_WRITE=1` and the identifiers named in `scripts/check_common.py`, knowing that call creates state or spends money.
4. Send the provider's own test webhook for any inbound connector and confirm a `202`/`200` with no `WebhookRejected` in the log.
