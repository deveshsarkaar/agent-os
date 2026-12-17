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

## Read from the reels on 17 December (captions, public pages)

These are the actual features the reels advertise, with what we do about each.

### A. 3D walkthrough for builders (`jagjeetsingh.growth`)
No brochure, no repeated site visits: one link, the buyer walks the whole flat on the phone.
Built for pre-launch, new launch and NRI buyers. **Status: next.** For us this is a link per unit,
opened in the browser, plus a "walkthrough sent" event on the lead so the agent can follow up.

### B. Social media agent (`meghanify`)
Spots trends the moment they start, writes in the brand's voice, makes the design and the video,
schedules to Instagram, YouTube and LinkedIn, replies to DMs at midnight. Team only approves.
**Status: next.** Maps to Social studio; publishing needs the client's accounts connected.

### C. AI HQ with Brand Brain (30 agents, 6 departments, `sideeq.workspace`)
Header shows "agents active 05/30", a Trend Scout fed by Google Trends, Reddit, YouTube and
Instagram, and a Brand Brain that guides every agent. One tap to approve. **Status: partly built**
(office, approvals); Trend Scout and Brand Brain are next.

### D. Client Machine for freelancers and small agencies (`kaamchor_ai`)
Six agents: **Khoji** finds local businesses, **Jaanch** audits each website, **Dastak** writes a
pitch per gap in Hinglish WhatsApp and English email, **Peecha** runs follow-ups on day 3, 7 and 14,
**Milan** books a Google Meet when someone says yes, **Hisaab** updates the CRM and sends a nightly
report. Nothing is sent automatically; the owner sends one by one. **Status: next, and it fits us
well** because the same engine already has leads, drafts and approvals.

### E. Brain plus connectors (`ajsahni.ai`)
Agents named Research, Graphics Designer, Meta Ads, Newsletter and Instagram Organic, each with a
connector and a monthly cost shown in the header ("3 connectors, x3 $40"). **Status: partly built**
(tool catalog with per-agent permissions); showing connector cost per agent is next.

### F. Twenty employees, five departments (`kaamchor_ai`)
- **Sales:** Lead Finder, WhatsApp Replier, Lead Qualifier, Repeat-Order Bot
- **Support:** AI Receptionist, Missed-Call Rescuer, Inbox Sorter, FAQ Bot
- **Marketing:** SEO Writer, one video into five posts, Review Replier, Review Asker
- **Finance:** Bill Reader, Payment Chaser, Bank Statement AI, GST Clerk
- **Ops:** HR Screener, No-Show Stopper, Deadline Bot, Doc Chaser

**Status: the shapes we do not have yet** are Missed-Call Rescuer, Review Asker, Repeat-Order Bot,
No-Show Stopper, Payment Chaser and GST Clerk. These are the cheapest wins for an Indian broker.

## What we build next, in order
1. **Missed-call rescue + WhatsApp instant reply.** A broker's biggest loss is an unanswered call.
2. **Client Machine as an agency pack.** Same engine, sells to agencies as well as brokers.
3. **3D walkthrough link per unit.** Highest perceived value in a demo, and it fits pre-launch.
4. **Review Asker and no-show stopper.** Small, measurable, easy to explain to a client.
