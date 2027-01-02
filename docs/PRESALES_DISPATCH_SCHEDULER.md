# Presales dispatch-plan re-checks + 24x7 scheduler

Builds on the merged 90-day nurturing / cold outreach / lead recycling
queues (#182, `docs/PRESALES_NURTURING_RECYCLING.md`) — it does not
duplicate them. This layer is what runs *after* queueing, around the
clock, and it still never sends a WhatsApp/email or places a call:
every outcome is `send_mode="queued_only"`, approval-gated, and actual
delivery stays with the existing consent/approval + channel-adapter
path.

Code: `app/presales_dispatch/` (`windows.py` contact windows,
`dispatch.py` pure dispatch-plan, `service.py` tenant-scoped tick,
`routes.py` API under `/api/presales/scheduler`). Queued work reuses
the existing tenant tables `follow_up_tasks` and `event_outbox`, so
there is no new tenant table and no RLS-registry change
(`app/db.py` / `app/migrations/postgres_rls.py`). No LLM is called
(Gemini-only repo rule untouched, no keys read).

## Dispatch-plan re-check (item C gap)

Queueing and approval already check stop conditions; a lead can still
book a visit, opt out, be won/lost or exhaust attempts between
approval and the due time. `build_dispatch_plan(...)` therefore
re-checks every due item at dispatch-plan time:

- stop conditions: **visit booked, opt-out, won, lost, max attempts**
  (default cap 13, `planner.DEFAULT_MAX_ATTEMPTS`; attempts already
  made also cap `plan_nurturing` so a cadence never over-queues);
- recycling items are exempt only from `lost` (they exist because the
  lead is lost), lead-reply items from `lost`/`visit_booked`, visit
  reminders from `visit_booked` — opt-out, won and max attempts stop
  everything;
- outcomes: `stopped` (caller cancels), `deferred` (outside window,
  with `scheduled_at`), `awaiting_approval`, `ready`, `not_due`.

Visit-booked is read from real scheduled `site_visits`, opt-out from
`app.scheduler.record_opt_out` records (plus caller `preferences`),
attempts from completed follow-up tasks for the lead.

## 24x7 scheduler tick (item E)

`run_tick(db, tenant_id, now=...)` /
`POST /api/presales/scheduler/tick` — one idempotent, tenant-scoped
pass, safe from cron every few minutes including overnight:

1. **Lead reply queue** — a reply newer than our last outbound
   (`lead_touches`) becomes one approval-gated `lead_reply` task.
2. **Visit reminders** — visits inside the next 24h get one queued
   `visit_reminder` task (deferred honestly if quiet hours would push
   it past the visit).
3. **Follow-up due dispatch** — every due task is dispatch-planned
   (above); stopped items are cancelled with the reason, deferred
   items are rescheduled to the next allowed instant.
4. **Owner daily digest** — generated once per local day at/after
   `digest_hour` (default 20:00) and **queued** in `event_outbox`
   (`owner_digest_queued`, `sent=false`); a no-activity day queues an
   honest empty digest (`empty_reason="no_activity_today"`), before
   the hour it is `not_due`. Read it via
   `GET /api/presales/scheduler/owner-digest`.
5. **Run log** — every tick writes `scheduler_run_log`;
   `GET /api/presales/scheduler/run-log`. Re-running the same tick
   instant returns the existing log (`duplicate=true`) and changes
   nothing.

## Contact windows

The scheduler runs 24x7; contact does not. Calling tasks are only
scheduled in the region daytime window (default **09:00–21:00
Asia/Kolkata**) and message channels (WhatsApp/email/sms) respect
quiet hours outside their window (same default). Timezone and hours
are configurable per tick (`WindowConfig` / request fields) or via
`PRESALES_SCHEDULER_TZ`, `_CALL_START`, `_CALL_END`,
`_MESSAGE_START`, `_MESSAGE_END`, `_DIGEST_HOUR` env vars. An unknown
timezone falls back to Asia/Kolkata, never silently to UTC.

## Out of scope / follow-ups

- No real sends/calls, no merge/deploy/live wiring: a cron/systemd
  timer calling the tick (or `run_tick` from a worker) is the deploy
  step, and sending a queued digest/touch stays with the existing
  approval + adapter path.
- `app/scheduler.py` (cadence/rescue/no-show/report automation) is
  unchanged; this tick is the approval-gated presales counterpart.
- No `app/integrations/**`, `web/**` or `web-next/**` files touched.
