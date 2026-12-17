# Agent OS

A multi-department AI office. Every agent on screen is backed by a real workflow:
LangGraph runs the work, the dashboard listens to its events, and nothing goes out
without human approval.

## What is in this first slice

- `app/graph.py` - LangGraph outreach workflow: research -> qualify -> draft -> approve -> send -> log
- `app/events.py` - in-process event bus feeding the dashboard over SSE
- `app/registry.py` - departments, agent templates and connectors
- `app/main.py` - FastAPI service: bootstrap, SSE stream, run, agents, approvals
- `web/` - isometric office UI: click an agent to see what it is doing, add a member through a connector

## Run locally

```bash
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8080
```

Open http://localhost:8080

## Run on the VPS

```bash
docker compose up -d --build
```

The app listens on 8080. Put it behind the existing reverse proxy on a new subdomain;
no existing site, DNS record or container is touched.

## Design rules

1. The UI never invents activity. Every bubble, counter and log line comes from a
   workflow event.
2. Risky steps (send, publish, spend) pause on a LangGraph interrupt and wait for a
   human decision in the approval queue.
3. Adding a team member means connecting an account. The agent is created with that
   connector's tools and its own skills.
4. Multi-tenant from day one: every table and event carries `tenant_id`.

## Roadmap

- Slice 1 (this commit): outreach workflow, live office, agent drawer, add member
- Slice 2: Business Brain (vector memory per tenant) wired into every prompt
- Slice 3: Social studio (research -> script -> avatar video -> post), comments auto-reply
- Slice 4: Ads lab (Meta, Google, LinkedIn) with budget approvals
- Slice 5: SEO / AEO / GEO / VEO desk and Support desk
- Slice 6: Floor manager and CEO rollups, daily WhatsApp report
