# GLM-5.3 FlashX live test path (optional)

Production default remains **`RETELL_AGENT_ID`** (current Amy / Retell LLM).  
GLM is a **separate Custom LLM test agent** used only when a manual call sets `use_glm_test=true`.

## Official model / endpoint

| Item | Value |
|---|---|
| Model ID | `glm-5.3-flashx` |
| OpenAI-compatible base | `https://api.z.ai/api/paas/v4/` |
| Chat Completions | `https://api.z.ai/api/paas/v4/chat/completions` |
| Thinking | Forced `enabled` — use `GLM_REASONING_EFFORT=low` |

Docs: [GLM-5.3-Flash/FlashX](https://docs.z.ai/guides/vlm/glm-5.3-flash), [Quick Start](https://docs.z.ai/guides/overview/quick-start).

## Env (dedicated — not ANALYSIS_*)

```env
GLM_LIVE_ENABLED=true
GLM_API_KEY=...          # also accepts legacy glm_api_key
GLM_API_BASE=https://api.z.ai/api/paas/v4/
GLM_LIVE_MODEL=glm-5.3-flashx
GLM_REASONING_EFFORT=low
RETELL_GLM_TEST_AGENT_ID=agent_...   # separate Custom LLM agent
# optional: GLM_WS_SHARED_SECRET=...
```

Keep `RETELL_AGENT_ID` unchanged.

## Restricted tunnel

`scripts/webhook_tunnel_proxy.py` now also upgrades **`/llm-websocket/*`** to the FastAPI app on `:8000`.

Point cloudflared (or equivalent) at `http://127.0.0.1:18080` and set `PUBLIC_BASE_URL` to the tunnel HTTPS origin.

## Remaining Retell dashboard steps

1. **Do not edit** the production Amy agent (`RETELL_AGENT_ID`).
2. Create a **new** Retell agent:
   - Response engine: **Custom LLM**
   - Custom LLM URL: `wss://<PUBLIC_BASE_URL host>/llm-websocket`  
     (If `GLM_WS_SHARED_SECRET` is set, append `?token=<secret>`.)
   - Voice: **Marissa**
   - Copy transfer destination / warm-transfer whisper settings from Amy
3. Publish that agent and put its id in `RETELL_GLM_TEST_AGENT_ID`.
4. Restart API + webhook proxy after env changes.
5. Check readiness (no call placed):

   `GET /api/v1/glm-live/readiness?probe=true`

6. Place **one manual** allowlisted call with `use_glm_test=true` (Leads UI checkbox or API body).  
   Campaigns always use production `RETELL_AGENT_ID`.

## What the bridge supports

- Streaming replies + barge-in cancel on newer `response_id`
- Amy approved Knowledge & Pitch / safety rules as system prompt
- Tools: `save_handoff`, `transfer_call` (`transfer_number`), `request_callback`, `opt_out`, `end_call`

Mock tests and the Z.AI probe **do not** prove live Retell readiness.
