# Presales P1 — speed-to-lead voice agent + WhatsApp agent

Backend for presales items 1+2. Nothing in this package places a
call or sends a WhatsApp message: every outbound action is queued
tenant-scoped in `approval_pending`, approval hands it to a provider
interface, and the only built-in provider honestly reports
`approved_not_connected` until a real telephony/WhatsApp adapter is
wired in by its owner.

## 1. Speed-to-lead voice agent

- `POST /api/presales/enquiries/new` creates the lead from a fresh
  enquiry and queues voice attempt #1 immediately;
  `POST /api/presales/enquiries` does the same for an existing lead
  (idempotent per lead — one chain, attempt #1 is never duplicated).
- Language is the buyer's: explicit preference, else detected from
  the enquiry message (Devanagari → Hindi, Roman Hindi → Hinglish,
  otherwise English), else Hinglish.
- SLA is recorded, not claimed: each attempt row carries
  `enquiry_at`, `due_at` (= enquiry + `sla_target_seconds`, default
  60), `queued_at`, `seconds_to_queue`/`seconds_to_call` and
  `sla_met`. A late queue shows `sla_met: false`.
- `POST /api/presales/attempts/{id}/decide` approves/rejects.
  Approval with no provider connected ends in
  `approved_not_connected` — no call is fabricated.
- `POST /api/presales/attempts/{id}/outcome` records the provider /
  operator outcome (`answered` closes the chain; `no_answer` /
  `busy` / `failed` queue the next attempt, 15 minutes later, up to
  3 attempts). After the last failed attempt the chain queues a
  WhatsApp `fallback_message` in the buyer's language
  (`fallback_queued`), itself approval-pending.
- `GET /api/presales/speed-to-lead` returns per-enquiry call status,
  attempt number, language, seconds-to-call and SLA state, plus
  pending counts and honest provider connection state.
  `GET /api/presales/attempts` is the attempt log.

## 2. WhatsApp agent

- `POST /api/presales/whatsapp/inbound` takes one inbound buyer
  message, classifies intent (`greeting`, `price`, `brochure`,
  `visit`, `handover`, `general`), keeps per-lead session state
  (`greeting → qualifying → brochure_offered / visit_booking →
  booked / handover`), and queues the reply for approval
  (`sent: false` always). The buyer's own script/words set the reply
  language each message.
- Replies are drafted by Gemini when `GEMINI_API_KEY` is configured
  (`drafted_by: "gemini"`), otherwise by labelled Hindi/Hinglish/
  English templates (`drafted_by: "template"`). Gemini is the only
  model provider consulted.
- Brochures: `POST /api/presales/brochures` registers a brochure
  asset for a property. The agent queues a `brochure_share` only
  when a registered brochure exists; otherwise it replies that none
  is registered yet (`brochure_status: "not_registered"`) instead of
  inventing a link.
- Site visits: with a property and a concrete future slot the agent
  books through the existing `app.visits` service and queues a
  `visit_confirmation`; without a slot it asks for one
  (`visit_booking` state) and books nothing.
- `GET /api/presales/outbound` + `POST /api/presales/outbound/{id}/decide`
  are the approval queue for replies, brochure shares, fallbacks and
  confirmations.

## Boundaries and dependencies

- Tenant isolation on every row; another tenant's lead/attempt/item
  answers 404. Writes need an authenticated member; reads accept the
  demo tenant in demo mode (honest empty states for the presales
  screens, PR #180).
- Optional lead scoring is an injected callable used for scoring
  only (e.g. a Jev-backed scorer); by default the score is
  `null` / `not_configured`. Scoring never sends, approves or books.
- LangGraph is not a declared dependency (absent from
  `requirements.txt`), so flows use `app/presales/graph.py`:
  `add_node` / `add_edge` / `set_entry_point` / `compile()` →
  `invoke(state)`, the same interface as the pack engine in PR #174.
- Lead intake (`app/leads/routes.py`, touched by PR #173) is not
  modified; wiring `on_new_enquiry` into portal intake is a one-line
  follow-up once #173 lands. Real-estate deep flows (#168) and the
  pack engine (#174) are not depended on at runtime.
- Tables (`presales_call_attempts`, `presales_outbound_queue`,
  `presales_brochures`, `presales_whatsapp_sessions`) are additive
  and created on first use, same pattern as `app.visits`.
