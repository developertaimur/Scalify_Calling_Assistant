# Scalify Agency — Project Context

**Authoritative product context.** Root `PROJECT_CONTEXT.md` only points here.

Company: Scalify Agency  
Services: Google Ads, Meta Ads, website development, graphic design  
Language: English  
Initial campaign destinations: USA only

## Roles

- **Retell**: voice, telephony, transfers, call events, transcripts/analysis
- **Python backend**: leads, eligibility/suppression, campaigns, jobs, handoffs, appointments, follow-up scheduling, provider adapters, APIs
- **Next.js frontend** (`frontend/`): operator dashboard (Vercel later). Does **not** talk to SQLite or Retell webhooks/tools directly.

## Confirmed product rules

- Cold outreach: never invent prior inquiry history
- Interested customers: offer expert transfer after explicit agreement
- Human takeover: **Zoom Phone** (E.164/SIP Path A)
- Busy customers: offer callback preference; callback ≠ booked appointment
- Calendly: deferred
- Follow-ups: **SMS first**; WhatsApp later
- Pricing and payment: humans only; agent does not quote prices
- Explicit opt-out: suppress permanently; re-import must not reactivate

## Unresolved (do not invent)

- One vs multiple transfer numbers (UI supports one default sales number initially)
- Sales-team availability/timezone details beyond user fields
- Calendar provider and meeting duration (stub; no fake bookings in UI)
- SMS provider and exact timing (draft policy only; sending disabled)
- Follow-up attempt limits beyond draft SMS policy
- Deployment host

## Docs in this folder

| File | Purpose |
| --- | --- |
| `IMPLEMENTATION_PLAN.md` | Milestone status |
| `BACKEND_STATUS.md` | Evidence-based feature audit |
| `AGENT_BEHAVIOR.md` | Conversation rules (v2 warm AmE style) |
| `APPROVED_KNOWLEDGE.md` | Approved claims only |
| `RETELL_PROMPT_DRAFT.md` | Versioned Retell prompt draft (paste + publish in Retell) |
| `RETELL_TUNING_CHECKLIST.md` | Proposed speech settings (dashboard-only; not set by prompt) |

## Runtime honesty

- Next.js replaces the earlier Jinja2 product UI plan; Jinja remains legacy/local.
- Saving an expert E.164 updates SQLite routing for `save_handoff` only — **not** automatic Retell Transfer Call sync.
- Stub calendar/SMS must never be shown as booked/sent/delivered.
