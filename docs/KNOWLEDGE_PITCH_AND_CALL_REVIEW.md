# Knowledge & Pitch + Call Review

Dashboard features for editing Scalify prompt/knowledge content and reviewing completed calls for improvement suggestions.

This is **prompt and knowledge coaching**, not model fine-tuning. Applying a suggestion updates a **draft only**. Publishing to Retell is a separate explicit action.

## Knowledge & Pitch

- Editor for business facts (company, services, FAQs, claims) separate from conversation instructions (greeting, pitch, objections, busy/callback/transfer).
- Save Draft, Preview, Compare draft vs published, Clear Draft, Version history + restore as draft.
- Publish to Retell updates **only** `general_prompt` and `begin_message` on the Retell LLM, then creates/publishes an agent version and **verifies** remote content before marking Published.
- Conflicting Retell-side edits are detected via stored fingerprints; force publish requires operator confirmation.
- Voicemail stays under **Settings → Voicemail** (not duplicated here).
- Outbound calls use `override_agent_version=latest_published` so published Retell versions are what live dials use.

## Call Review & Improvements

- List/filter completed calls; detail shows transcript turns, optional recording when available, callback/handoff, and prompt version (`unknown` when not captured).
- Analyze for improvements via configurable server-side provider (`ANALYSIS_*` env). Shows “Analysis provider not configured” until credentials exist.
- Transcripts are redacted and wrapped as untrusted data before provider calls.
- Suggestion workflow: Pending → Approved/Rejected → Apply to draft. Never auto-publishes to Retell. Never auto-adds customer statements as company knowledge.

## Environment

```env
ANALYSIS_PROVIDER=none
ANALYSIS_API_KEY=
ANALYSIS_API_BASE=https://api.openai.com/v1
ANALYSIS_MODEL=gpt-4.1-mini
```

Retell publish still uses existing `RETELL_API_KEY` / `RETELL_AGENT_ID`.

## Local startup

```bash
# Backend (runs alembic on boot)
.\.venv\Scripts\python.exe -m scalify_calling

# Worker (needed for analysis jobs)
.\.venv\Scripts\python.exe -m scalify_calling.worker

# Frontend
cd frontend
npm run dev
```

Open `/knowledge` and `/call-review` in the dashboard.

## Manual Retell notes

- First publish from Scalify requires a Retell agent with a `retell-llm` response engine.
- Tools, voice, model, webhooks, and routing are preserved by omission on LLM update; verification fails if `general_tools` change unexpectedly.
- Do not paste customer PII into approved knowledge.
