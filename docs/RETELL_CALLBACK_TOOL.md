# Retell tool: `request_callback` (manual dashboard setup)

**Local code provides the endpoint.** You must still add the custom function in Retell and publish the agent.

## Tool

| Field | Value |
| --- | --- |
| Name | `request_callback` |
| Method | POST |
| URL | `{PUBLIC_BASE_URL}/api/retell/tools/request_callback` |
| Auth | Retell signs the body; Scalify verifies `x-retell-signature` |

Example URL:

```text
https://singh-bouquet-tap-luis.trycloudflare.com/api/retell/tools/request_callback
```

(Replace the host whenever the Cloudflare tunnel URL changes.)

## JSON schema (parameters)

```json
{
  "type": "object",
  "properties": {
    "preferred_datetime_local": {
      "type": "string",
      "description": "Confirmed local date and time, e.g. 2026-11-04 15:00"
    },
    "timezone_name": {
      "type": "string",
      "description": "IANA timezone confirmed with the customer, e.g. America/New_York"
    },
    "preferred_window": {
      "type": "string",
      "description": "Human phrase the customer used, e.g. tomorrow at 3pm Eastern"
    },
    "service_requested": { "type": "string" },
    "main_requirement": { "type": "string" },
    "conversation_summary": { "type": "string" },
    "idempotency_key": {
      "type": "string",
      "description": "Stable key for this request; reuse on retries"
    }
  },
  "required": ["preferred_datetime_local", "timezone_name", "preferred_window"]
}
```

## Prompt rule (busy path)

See `docs/RETELL_PROMPT_DRAFT.md` v2.1 and `docs/AGENT_BEHAVIOR.md`. Paste/publish in Retell after review.

## What code already does

- Idempotent save linked to lead + Retell call id
- Stores UTC `preferred_at` + customer timezone
- Sets outcome to callback requested immediately
- Cancels pending callbacks on `opt_out`
- Does not auto-redial or send SMS for this flow
- Dashboard Callbacks + call detail show the request

## Manual Retell steps

1. Agent → custom functions → add `request_callback` with the URL and schema above.
2. Update prompt with the busy/callback section from `RETELL_PROMPT_DRAFT.md`.
3. Save / **publish** the agent version.
4. Keep tunnel + `PUBLIC_BASE_URL` aligned so Retell can reach the tool.
