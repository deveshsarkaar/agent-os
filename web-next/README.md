# web-next — Ghar Leads shell (Next.js 14 + TypeScript)

FE-PROD-01. A typed Next.js App Router shell for the Ghar Leads (real-estate) workspace.
It reads the **same FastAPI endpoints** as the legacy `web/` page: no new backend routes, no mocks, no hardcoded numbers.

## Routes

| Route | Legacy equivalent | APIs (GET unless noted) |
| --- | --- | --- |
| `/` Home | Ghar Leads landing/office page | `/api/bootstrap`, `/api/kpis`, `/api/company/workforce?limit=200`, `/api/company/overview?days=` + `POST /api/company/workforce/dispatch` |
| `/leads` | Leads inbox | `/api/leads?limit=100` |
| `/reports` | Reports drawer | `/api/reports/summary?days=7\|30`, `/api/reports/top-services?days=7\|30` |
| `/approvals` | Pending approvals drawer | `/api/bootstrap` (pending), `POST /api/approvals/{thread_id}?decision=approve\|reject` |
| `/industries` | `web/industries.html` | `GET /api/industries` — cards open `/onboarding?pack=<slug>` |
| `/onboarding` | `web/onboarding.html` | `GET /api/industries`, `POST /api/onboarding/preview` — activation deliberately unavailable |

## Layout

- Desktop: sticky top bar with Home / Leads / Reports / Approvals.
- Mobile (<= 720px): top links collapse into a fixed bottom tab bar, cards go single column, tables scroll horizontally.

## Commands

```bash
cd web-next
npm ci            # first run: npm install
npm run typecheck # tsc --noEmit
npm run build     # next build
npm run dev       # http://localhost:3001, proxies /api/* to BACKEND_ORIGIN
```

Environment:

- `BACKEND_ORIGIN` (server side, default `http://127.0.0.1:8000`): where next.config.mjs rewrites `/api/*` in `next dev` / `next start`. In production put the app behind the same origin as the API (or set this to the internal API URL).
- `NEXT_PUBLIC_API_BASE` (optional, default empty): prefix for API calls when the API lives on another origin.

## Behaviour notes

- Numbers are only what the backend returns. `null` metrics render as an em dash; growth percentages only when the API sends them.
- `/api/reports/*` accepts only `days=7` or `days=30`; the report screen offers exactly those two windows.
- Reports endpoints are authenticated (`current_user`). The client sends `Authorization: Bearer <token>` when `window.apiToken()` exists or a token is in `localStorage.api_token` / `localStorage.token`; otherwise it calls anonymously and shows the backend's answer (e.g. HTTP 401) verbatim.
- The home screen polls workforce + overview every 8 s while the tab is visible.

## Status of FE-PROD-01

Done in this PR: project scaffold, typed API client and response types, four routes above, responsive layout.

Not yet in this PR (tracked on the front-end board):
- photoreal 3D office and hero characters (FE-PROD-02);
- named voice assistant panel (FE-PROD-05, LiveKit wiring);
- drawers that are secondary modules on the legacy page: Team directory, Tools & connectors, Campaigns detail, Settings, lead outreach form.

Verification: authored in a sandbox without npm registry access, so `npm ci`, `npm run typecheck` and `npm run build` have NOT been executed yet. Run them before merge; CI (`.github/workflows/ci.yml`) only runs Python checks and does not cover `web-next/`.


## FE-PROD-13 parity additions

- `/industries`: live industry grid with search, counts, Other card and pack links into `/onboarding?pack=<pack>`. Cards use the backend `pack_key` when present (falling back to the industry slug); onboarding accepts a pack key or hyphenated slug and matches `pack_key`/`slug` from `/api/industries`.
- `/onboarding`: five-step wizard (Industry → Business → Kaam → Team → Preview), pack preselection from `?pack=`, optional-step Skip defaults, live departments from `POST /api/onboarding/preview`, and the exact unavailable activation message: “Backend activation endpoint abhi nahi aaya — aapki details save nahi hui”.
- Home employee rows now open an **Agent work screen** drawer using `GET /api/agents`, `GET /api/company/workforce?limit=200` and `GET /api/reports/digest` (10 s polling while visible), showing current task, done/failed/runs today, company-wide team counts, tools/skills, last activity and department activity.
- Navigation: top bar and mobile tab bar include Industries and Onboarding.
- Verification in this sandbox: TypeScript syntax check passed for all files; full `npm ci` / `npm run typecheck` / `npm run build` was not available offline — run them before merge.
