# Implementation plan status

| Milestone | Status | Notes |
| --- | --- | --- |
| 1–10 Backend core | Done / partial | See `BACKEND_STATUS.md` |
| 11 Frontend | Next.js in `frontend/` | App Router dashboard; Jinja frozen as legacy |
| Zoom Phone | Confirmed Path A | Expert E.164 in Settings; manual Retell setup still required |
| Calendly | Deferred | UI shows Coming later |
| SMS | Draft only | Provider unset; sending disabled |

## Frontend stack

- Next.js (App Router) + TypeScript + Tailwind + Lucide
- BFF proxy at `/api/proxy/*` → FastAPI `/api/v1/*`
- HttpOnly session cookie via `/api/auth/login`

## Backend additions for UI

Metrics, readiness, search, campaign detail/preflight, callbacks list/patch, handoffs list/review, experts patch, worker heartbeat, SMS draft policy, auth me/logout.

## Operator next steps

1. Approved knowledge copy
2. Paste Retell prompt + configure Transfer Call / custom functions
3. Controlled Zoom Phone transfer test
4. Choose SMS provider before enabling follow-ups
