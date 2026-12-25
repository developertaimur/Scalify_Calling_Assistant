# Scalify Calling Assistant

Local operations dashboard for **Scalify Agency** outbound calling.

It manages leads, CSV imports, campaigns, live and simulated Retell calls, human handoffs, callback requests, SMS follow-ups, Knowledge & Pitch publishing, and post-call review.

The default mode is **simulation**. Live calls require credentials, allowlists, and an explicit operator confirmation. This repo is **localhost-first** and is not production-ready as-is.

## What it does

- Lead CRUD, CSV import (map / preview / commit), and phone normalization
- USA / country allowlists and permanent opt-out suppression
- Simulated calls (`DRY_RUN=true`) that never contact Retell
- One live test call at a time, with idempotency, reconcile, and a live-call lock
- Campaigns: start / pause / resume / stop, plus a separate worker process
- Next.js operator UI at `http://127.0.0.1:3000`
- Retell webhooks with `x-retell-signature` verification (no bypass)
- In-call tools: `opt_out`, `save_handoff`, `request_callback`
- Transfer path: explicit yes → `save_handoff` → `transfer_call` (Zoom Phone E.164/SIP)
- Callback requests are **not** calendar bookings (calendar/Calendly remain stubbed)
- Missed-call SMS scheduling (Telnyx optional; stub until the sender is ready)
- Knowledge & Pitch: draft / preview / publish `general_prompt` and `begin_message` to the production Retell LLM
- Call Review: redacted transcripts and optional analysis (`ANALYSIS_*`)
- Optional **GLM-5.3 FlashX** Custom LLM **test** agent — production Amy (`RETELL_AGENT_ID`) stays the default

## Architecture

| Layer | Role |
| --- | --- |
| **Retell** | Voice, telephony, transfers, call events, transcripts |
| **FastAPI backend** (`scalify_calling/`) | Leads, eligibility, campaigns, tools, webhooks, SQLite |
| **Next.js frontend** (`frontend/`) | Operator dashboard. Does not talk to SQLite or Retell secrets directly |
| **Worker** | Campaign dialing, SMS send, analysis jobs |
| **Webhook proxy** (`scripts/webhook_tunnel_proxy.py`) | Exposes only webhooks, Retell tools, and optional `/llm-websocket` |

Conversation rules: [`docs/AGENT_BEHAVIOR.md`](docs/AGENT_BEHAVIOR.md), [`docs/RETELL_PROMPT_DRAFT.md`](docs/RETELL_PROMPT_DRAFT.md).

## Product rules

- Cold outreach: never invent a prior inquiry
- Never quote prices; humans handle pricing
- Transfer only after explicit agreement
- Callback ≠ booked appointment
- Opt-out suppresses the number permanently (re-import cannot reactivate)
- Stub calendar/SMS must never be shown as booked, sent, or delivered
- Related digital services (apps, software, automation, integrations) are acknowledged and referred to a specialist — never rejected just because they are missing from approved knowledge

## Requirements

- Windows PowerShell is documented below. Linux and macOS work with the same Python/npm steps.
- Python 3.12+
- Node.js (for the Next.js UI)
- Optional: Retell account, Cloudflare tunnel (`cloudflared`), Z.AI key (GLM test only), Telnyx (SMS)

## Setup (Windows PowerShell)

```powershell
cd C:\Users\abc\Desktop\Scalify_Calling_Assistant
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }

cd frontend
npm install
if (-not (Test-Path .env.local)) { Copy-Item .env.example .env.local }
```

Fill `.env` locally. **Never commit `.env`.** Copy values from `.env.example` only. The browser never receives provider secrets.

### Start the stack

Terminal 1 — API:

```powershell
cd C:\Users\abc\Desktop\Scalify_Calling_Assistant
.\.venv\Scripts\python.exe -m scalify_calling
```

Terminal 2 — UI:

```powershell
cd C:\Users\abc\Desktop\Scalify_Calling_Assistant\frontend
npm run dev
```

Terminal 3 — campaign worker (needed for campaigns, SMS, and analysis jobs):

```powershell
cd C:\Users\abc\Desktop\Scalify_Calling_Assistant
.\.venv\Scripts\python.exe -m scalify_calling.worker
```

URLs:

- Dashboard: http://127.0.0.1:3000
- API: http://127.0.0.1:8000
- OpenAPI (dev): http://127.0.0.1:8000/docs
- Health: `GET /api/v1/health`

Migrations run on startup. Manual apply:

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
```

Tests:

```powershell
.\.venv\Scripts\python.exe -m pytest
```

The virtual environment does not need to be activated. `tzdata` is included so IANA timezones such as `America/New_York` work on Windows.

## Dashboard pages

Overview · Leads · Campaigns · Calls · Call Review · Knowledge & Pitch · Human Handoffs · Callbacks · SMS · Settings

Legacy Jinja screens remain on port 8000 for local use. The product UI is Next.js.

## Environment

| Name | Purpose |
| --- | --- |
| `DRY_RUN` | `true` = simulation only |
| `RETELL_API_KEY` | Server-side Retell key |
| `RETELL_AGENT_ID` | **Production Amy** agent (default for campaigns and normal calls) |
| `RETELL_FROM_NUMBER` | Originating E.164 number |
| `TEST_ALLOWED_NUMBERS` | Comma-separated E.164 destinations. Empty = no live calls |
| `ALLOWED_DESTINATION_COUNTRIES` | ISO codes, e.g. `US` |
| `PUBLIC_BASE_URL` | Public HTTPS tunnel origin |
| `AUTH_REQUIRED` / `REQUIRE_AUTH_FOR_API` | Turn on before any non-localhost exposure |
| `ANALYSIS_*` | Optional post-call review provider |
| `MESSAGING_PROVIDER` / `TELNYX_*` | SMS follow-ups (see [`docs/TELNYX_SMS.md`](docs/TELNYX_SMS.md)) |
| `GLM_*` / `RETELL_GLM_TEST_AGENT_ID` | Optional FlashX test path only (see [`docs/RETELL_GLM_TEST.md`](docs/RETELL_GLM_TEST.md)) |

Restart the API after changing `.env`.

## Simulation

Leave `DRY_RUN=true`. Add a lead or import `examples/fictional_leads.csv`. Simulate from the lead page. Transcripts start with `[SIMULATED]`. Fictional rows cannot be live-dialed.

## One live test

1. Put an approved phone in `TEST_ALLOWED_NUMBERS` and country in `ALLOWED_DESTINATION_COUNTRIES`.
2. Fill the Retell key, **production** `RETELL_AGENT_ID`, and from-number.
3. Set `DRY_RUN=false` and restart the API.
4. Expose webhooks and tools through the restricted proxy and tunnel. Do **not** publish port 8000.
5. Confirm the paid-call checkbox and place the call.

Retell prompt variables sent by this app: `customer_name`, `company_name`, `service_needed`. Notes are not sent. `lead_id` and `call_attempt_id` are metadata only.

Custom function URLs (must match the current `PUBLIC_BASE_URL`):

- `/api/retell/tools/opt_out`
- `/api/retell/tools/save_handoff`
- `/api/retell/tools/request_callback`

Webhook: `/api/webhooks/retell`

The destination comes from the saved lead, not from the browser. Only one live test can be active. A timeout or 5xx response is stored as uncertain and is not retried until you use **Reconcile**.

### Local tunnel (restricted)

```powershell
.\.venv\Scripts\python.exe scripts\webhook_tunnel_proxy.py
cloudflared tunnel --url http://127.0.0.1:18080
```

Set `PUBLIC_BASE_URL` to the `https://….trycloudflare.com` URL and update Retell webhook and tool URLs. The proxy forwards only:

- `POST /api/webhooks/retell`
- `POST /api/webhooks/telnyx/messaging`
- `POST /api/retell/tools/*`
- WebSocket `/llm-websocket/*` (GLM test path)

## Optional GLM-5.3 FlashX test path

Production calls always use `RETELL_AGENT_ID`.

GLM is a **separate** Custom LLM agent (`RETELL_GLM_TEST_AGENT_ID`), selected only for a manual allowlisted call with the GLM checkbox or `use_glm_test=true`.

- Model: `glm-5.3-flashx`
- Base: `https://api.z.ai/api/paas/v4/`
- Thinking cannot be disabled on FlashX; use `GLM_REASONING_EFFORT=low`
- Readiness (does not place a call): `GET /api/v1/glm-live/readiness?probe=true`

Do not point campaigns or the default Call button at the GLM test agent.

## Security

- Do not commit `.env`, `data/scalify.db`, uploads, or API keys
- Browser never receives Retell, GLM, or Telnyx secrets
- Webhooks fail closed on invalid `x-retell-signature`
- Add authentication before exposing the UI beyond this computer

## Data / gitignore

Ignored: `.env`, `.venv/`, `data/*.db`, uploads, backups, logs, `frontend/node_modules`, `frontend/.next`, `frontend/.env.local`

Backup SQLite while the app is stopped, or use the SQLite backup API. Restore by replacing `data/scalify.db` after stopping the app.

## Docs

| File | Purpose |
| --- | --- |
| [`docs/PROJECT_CONTEXT.md`](docs/PROJECT_CONTEXT.md) | Product rules |
| [`docs/IMPLEMENTATION_PLAN.md`](docs/IMPLEMENTATION_PLAN.md) | Milestone status |
| [`docs/BACKEND_STATUS.md`](docs/BACKEND_STATUS.md) | Feature evidence |
| [`docs/AGENT_BEHAVIOR.md`](docs/AGENT_BEHAVIOR.md) | Amy conversation rules |
| [`docs/APPROVED_KNOWLEDGE.md`](docs/APPROVED_KNOWLEDGE.md) | Approved claims |
| [`docs/RETELL_PROMPT_DRAFT.md`](docs/RETELL_PROMPT_DRAFT.md) | Prompt draft |
| [`docs/KNOWLEDGE_PITCH_AND_CALL_REVIEW.md`](docs/KNOWLEDGE_PITCH_AND_CALL_REVIEW.md) | Knowledge publish and call review |
| [`docs/RETELL_CALLBACK_TOOL.md`](docs/RETELL_CALLBACK_TOOL.md) | Callback tool wiring |
| [`docs/RETELL_VOICEMAIL.md`](docs/RETELL_VOICEMAIL.md) | Voicemail policy |
| [`docs/TELNYX_SMS.md`](docs/TELNYX_SMS.md) | Missed-call SMS |
| [`docs/RETELL_GLM_TEST.md`](docs/RETELL_GLM_TEST.md) | GLM FlashX test path |
| [`docs/RETELL_TUNING_CHECKLIST.md`](docs/RETELL_TUNING_CHECKLIST.md) | Speech settings proposals |

## Deployment

Do not deploy this milestone as-is. SQLite needs a persistent disk and a single writer. Put HTTPS and auth in front of any public host. Supervise the API, worker, and tunnel.

Health check: `GET /health` and `GET /api/v1/health` return mode and database status. They do not return secrets.
