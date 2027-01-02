# AI Workforce OS (Agent OS)

A white-label platform where a business rents an AI office. A client picks an
industry, enters company details, and gets named agent-employees with tools,
KPIs and an approval queue. One engine serves every industry: an industry is
JSON configuration (a "pack" under `app/packs/`), never a separate app. The
pilot industry is real estate, and the model provider is Gemini.

Two rules shape everything else:

1. The dashboard never shows anything the backend did not do. Every counter,
   bubble and log line comes from a stored row or a workflow event.
2. Anything that messages a customer or spends money waits for a human.
   Risky steps pause in the approval queue instead of running unattended.

## Architecture

```text
Browser (web/)
    |  REST + Server-Sent Events (/api/events)
    v
FastAPI app (app/main.py)
    |-- Auth + tenant resolution (app/security.py)
    |-- Industry packs: JSON config (app/packs/*.json)
    |-- Orchestrator (app/orchestrator.py)
    |     durable, idempotent task queue stored in the database;
    |     an in-process worker thread claims tasks under a lease
    |-- Model provider (app/runtime.py): Gemini
    |-- Decision layer (app/decisions/): rules, with optional Jev
    |-- Connectors (app/connectors/): email, WhatsApp, Telegram
    v
SQLAlchemy models (app/models.py)
    SQLite in the pilot, PostgreSQL via docker-compose
    Every business table carries tenant_id; events go through an
    outbox table (EventOutbox) that the dashboard streams over SSE.
```

Key pieces:

- `app/main.py` — FastAPI service: auth, onboarding, bootstrap, KPIs, agents,
  runs, approvals, health/readiness, and the SSE event stream. It also starts
  the worker thread that executes queued tasks.
- `app/orchestrator.py` — workflow definitions, enqueue/claim/complete/fail
  with leases, retries with backoff, dead-lettering after repeated failure,
  and approval pauses (the `send` step requires approval).
- `app/models.py` — tenants, users, memberships, agents, workflow runs, task
  runs, approvals, audit events, the event outbox, usage records, meetings.
- `app/packs/` — one JSON file per industry (roles, workflows, KPIs).
- `app/runtime.py` — model provider abstraction; Gemini when configured.
- `app/decisions/` — decision engine: deterministic rules by default, Jev as
  an optional provider, with per-tenant policy overrides and metrics.
- `app/connectors/` — outbound channels (email, WhatsApp, Telegram).
- `app/voice/`, `app/meetings/` — optional voice agent and meeting routes;
  the API boots without the voice SDK installed.
- `web/` — the office dashboard UI, served by the same FastAPI app.

## Run locally

Requires Python 3.12.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # then fill in the values you need; see below
uvicorn app.main:app --reload --port 8080
```

Open http://localhost:8080 — the dashboard is served at `/`, the API under
`/api/`. Quick checks:

```bash
curl -sS http://localhost:8080/api/health
curl -sS http://localhost:8080/api/ready
curl -sS http://localhost:8080/api/kpis
```

With no provider key configured the app still boots in demo mode on a local
SQLite database; model-backed steps need a provider key (see below).

## Run with Docker

```bash
docker compose up -d --build
curl -sS http://127.0.0.1:8080/api/health
```

The root `docker-compose.yml` runs the app with PostgreSQL and publishes the
app on loopback only (`127.0.0.1:8080`). Put it behind your existing reverse
proxy on its own subdomain; do not expose the container port directly. For
the pilot deployment shape see `deploy/demo.compose.yml` and the runbook.

## Tests

```bash
pip install -r requirements.txt
ruff check app tests
pytest -q
```

CI (`.github/workflows/ci.yml`) runs the same lint and test commands on
Python 3.12 for every push and pull request.

## Environment variables

Names only — never commit real values. Set them in `.env` locally or in the
deployment environment; `.env.example` lists the common ones.

Core:

- `DATABASE_URL` — SQLAlchemy database URL (SQLite file in the pilot,
  PostgreSQL in the compose stack).
- `JWT_SECRET` — signing secret for auth tokens. Must be set outside local
  development.
- `TOKEN_TTL_SECONDS` — auth token lifetime.
- `ENVIRONMENT` — deployment environment name reported by `/api/health`.
  `production` also turns off `/openapi.json`, `/docs` and `/redoc`.
- `DEMO_MODE` — enables the explicit demo tenant; demo read endpoints
  are public only while it is on, otherwise they require a bearer
  token (401). Unset in production means off.
- `DEMO_TENANT_SLUG` — slug of the demo tenant used in demo mode.

Model and decision providers:

- `GEMINI_API_KEY` — Gemini provider key.
- `GEMINI_MODEL` — Gemini model name.
- `OPENAI_API_KEY` — optional alternate provider key.
- `JEV_API_KEY` — optional Jev decision-provider key; without it the rules
  fallback is used.
- `JEV_API_URL` — Jev endpoint override.
- `JEV_MODEL` — Jev model name.

Packs:

- `ENABLED_PACKS` — comma-separated industry pack keys to enable.
- `DEFAULT_PACK` — pack used when none is selected.

Voice (optional):

- `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` — LiveKit voice
  transport.
- `VOICE_API_BASE`, `VOICE_BROKER_NAME` — voice agent wiring.

Connectors (as enabled): SMTP settings such as `SMTP_PORT`, plus the
per-channel credentials read by `app/connectors/`. Check the connector you
are enabling for its exact variable names before deploying it.

## Operations

Deploy, rollback, logs, health/KPI checks, queue backlog handling, key
rotation, environment variables, the automation scheduler
(`python -m app.scheduler` — it does not start itself), the explicit
migration step (`python -m app.migrations.runner`) and backup/restore
are covered in [docs/RUNBOOK.md](docs/RUNBOOK.md). Current release
state and known limitations: [docs/RELEASE_NOTES.md](docs/RELEASE_NOTES.md).
