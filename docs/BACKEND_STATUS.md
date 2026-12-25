# Backend feature status (evidence-based)

Last reviewed against code and pytest. Passing unit tests ≠ production-ready and ≠ live Retell voice quality.

| Feature | Status | Evidence |
| --- | --- | --- |
| Lead CRUD API | Implemented and tested | `/api/v1/leads`, `tests/test_foundation_api.py` |
| CSV import (map/preview/commit) | Implemented and tested | `csv_import.py`, `tests/test_csv.py` |
| Phone normalization | Implemented and tested | `phones.py`, `tests/test_phones.py` |
| USA / allowlist restrictions | Implemented and tested | `ALLOWED_DESTINATION_COUNTRIES` + region `US`, live gates tests |
| Suppression store | Implemented and tested | `suppressions` table; re-import cannot clear |
| Manual simulation calls | Simulation only | `DRY_RUN` / simulate APIs; never hits Retell |
| Manual live call path | Implemented; needs integration verification | Allowlist + idempotency + reconcile; not auto-run against Retell in CI |
| Duplicate-call prevention | Implemented and tested | client_token / live lock tests |
| Webhook signature verify | Implemented and tested | `Retell.verify`; invalid signatures rejected |
| Event dedupe / ordering | Implemented and tested | `WebhookDelivery.dedupe_key`; status rank merge |
| Call reconciliation | Implemented; needs live verification | refresh/reconcile APIs + tests with fakes |
| Campaign start/pause/resume/stop | Implemented and tested | `campaign_service` + API; start blocked while `DRY_RUN` |
| Persistent worker + lease reclaim | Implemented and tested | `worker.py`; expired leases staggered requeue |
| Missed-call SMS follow-up | Implemented (Telnyx adapter + stub) | Schedules on `dial_no_answer` and optional post-voicemail; worker-sent; DRY_RUN simulates; live needs Telnyx env + `TELNYX_SMS_SENDER_READY` (see `docs/TELNYX_SMS.md`) |
| In-call opt-out tool | Implemented and tested | Signature-required tool; cancels pending outreach jobs |
| Handoff summary + retrieval | Implemented and tested | `/api/v1/handoffs`, transfer guidance endpoint |
| Expert routing | Implemented; needs operator destinations | `experts` / `service_routes` |
| Transfer outcomes | Implemented; needs provider event verification | Webhook transfer events + `/transfer-outcome` API |
| Callback requests | Implemented and tested | Retell `request_callback` tool + dashboard; status `requested` ≠ booked; UTC + customer tz |
| Calendar booking | Stub / placeholder | Returns `stub_recorded`; no real calendar event |
| Follow-up messaging | Stub / placeholder | Messaging adapter returns blocked; channel unresolved |
| Google Sheets | Stub / placeholder | Preview adapter only |
| Authentication | Partial | Session login exists; default `AUTH_REQUIRED=false`. Production start refuses without API auth |
| Deployment readiness | Not production-ready | Localhost-first; backups documented; no host deploy |
| Next.js dashboard | Implemented locally | `frontend/`; BFF proxy; Zoom Phone settings UI; SMS/Calendly deferred honestly |

## Blocked by operator decision

- Zoom Phone (callable E.164/SIP) vs Zoom Meetings (calendar link only)
- Real calendar provider + meeting duration
- Messaging channel (SMS / WhatsApp / etc.)
- Approved knowledge copy beyond placeholders
- Follow-up timing/limits
- Deployment host
