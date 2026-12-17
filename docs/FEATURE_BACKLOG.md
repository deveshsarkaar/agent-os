# Feature backlog from the reference reels

Every reel the owner sends adds one line here. Status is honest: **built** means code exists in
this repo and the dashboard reads it from the database; **next** means designed, not yet written;
**later** means a separate build.

| # | Feature | Where it lives | Status |
|---|---|---|---|
| 1 | Isometric office with agents at desks | `web/` | built |
| 2 | Live bubbles per department from real events | `EventOutbox` + SSE | built |
| 3 | KPI strip: leads, replies, visits, CPL | `/api/kpis` | built |
| 4 | Live leads panel with new-lead tags | `web/app.js` | built |
| 5 | Approval queue at the end of the pipeline | `orchestrator.request_approval` | built |
| 6 | Lead response workflow: validate → decide → reply → qualify → book → notify | `app/workflows/lead_response.py` | built |
| 7 | Structured decisions with rules fallback | `app/decisions/` | built |
| 8 | Gemini writing, OpenAI fallback, deterministic offline | `app/runtime.py` | built |
| 9 | Industry packs with `ENABLED_PACKS` gate | `app/packs/` | built |
| 10 | Voice agent, Hinglish, books visits, hands over | `app/voice/` | built (needs keys) |
| 11 | Real phone number over SIP | LiveKit SIP + carrier | next |
| 12 | Call recordings and transcripts on the call record | LiveKit egress | next |
| 13 | Meeting room: call all agents, owner talks to each, transcript stored | `app/meetings/` | next |
| 14 | Social studio: research → script → avatar video → edit → post | workflows | next |
| 15 | Ads lab: Meta, Google, LinkedIn campaigns with budget approval | workflows | next |
| 16 | SEO / AEO / GEO / VEO desk with citations | workflows | next |
| 17 | Outreach across WhatsApp, Telegram, Instagram DM, LinkedIn, email | tools | next |
| 18 | CRM sync and duplicate-lead detection | tools | next |
| 19 | Daily 8pm owner report | scheduler | next |
| 20 | Full 3D office: walking agents, tea tray, phone screens, client branding | Three.js scene | later |
| 21 | Per-industry room decor | pack config | later |

Rules for adding a reel feature:
1. It must map to a workflow step or a tool, never to a picture only.
2. If it is cosmetic, it goes to the 3D scene, not the dashboard numbers.
3. Anything that spends money or messages a customer waits for approval.
