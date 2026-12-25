# Retell tuning checklist (proposal only — do not auto-apply)

Verified against Retell docs (Oct 2026): [basic settings](https://docs.retellai.com/build/single-multi-prompt/configure-basic-settings), [backchannel](https://docs.retellai.com/build/interaction-configuration), agent API fields `responsiveness`, `interruption_sensitivity`, `voice_speed`, `enable_dynamic_responsiveness`, `enable_dynamic_voice_speed`, `enable_backchannel`, `backchannel_frequency`.

**Do not apply remotely yet. Do not place paid test calls without operator instruction.**

Companion prompt: `docs/RETELL_PROMPT_DRAFT.md` (v2). Pasting the prompt does **not** set voice, interruption, responsiveness, or speed — those are dashboard/API settings below. After changing either the prompt or these settings, **save/publish** the agent in Retell.

## Latency stack (what each layer is)

| Layer | Who owns it | Notes |
| --- | --- | --- |
| End-of-turn / response wait | Retell `responsiveness` (+ dynamic option) | Dashboard “820–1290 ms” is an estimate, not a live measurement |
| Model generation | Retell model choice | Backend cannot replace this |
| Voice synthesis | Retell voice + `voice_speed` | |
| Network / telephony | Carriers + Retell | |
| Backend tools | Scalify `/api/retell/tools/*` | Opt-out / handoff only when invoked |
| Calendar / transfer connect | Provider + PSTN | Transfer connect time is separate from reply latency |

Aspirational ordinary-reply feel: ~500–900 ms end-to-end. Not a guarantee. Backend optimization alone does not control voice latency.

## Proposed starting profile (balanced, not maximum)

| Setting | Proposed | Rationale |
| --- | --- | --- |
| Model | Keep current Suggested / current agent model | Do not switch only for cost/speed; compare instruction following + tools + voice |
| Voice | Prefer a warm, natural American English **female** voice if changing; otherwise keep current until audio review | Prompt style ≠ voice ID; pick/publish in Retell UI |
| `voice_speed` | `1.0` | Normal pace; adjust only after listening |
| `enable_dynamic_voice_speed` | `true` (optional trial) | Helps match caller pace; verify it does not rush |
| `responsiveness` | `0.85`–`0.95` | Slight wait so mid-sentence pauses are less often cut off; `1.0` = no added wait |
| `enable_dynamic_responsiveness` | `true` | Docs: slower speakers get more patience |
| `interruption_sensitivity` | `0.7`–`0.85` | Stop when interrupted / allow barge-in without max noise sensitivity |
| `enable_backchannel` | `true` with low–mid frequency | Start `backchannel_frequency` ~`0.4`–`0.6` |
| `backchannel_words` | Default or short set (`mm-hmm`, `okay`) | Test against the chosen voice |
| Reminder | Low / default | Avoid nagging on cold calls |
| Welcome | AI speaks first, short custom opener | Align with cold-outreach honesty |

## Example configuration patch (placeholders — not applied)

```json
{
  "responsiveness": 0.9,
  "enable_dynamic_responsiveness": true,
  "interruption_sensitivity": 0.8,
  "voice_speed": 1.0,
  "enable_dynamic_voice_speed": true,
  "enable_backchannel": true,
  "backchannel_frequency": 0.5,
  "backchannel_words": ["mm-hmm", "okay", "I see"]
}
```

Replace agent id / voice / model only after dashboard review. Fields must match the live Retell API for your agent type.

## Custom functions (public HTTPS)

| Name | Path | Notes |
| --- | --- | --- |
| `opt_out` | `{PUBLIC_BASE_URL}/api/retell/tools/opt_out` | Signature required |
| `save_handoff` | `{PUBLIC_BASE_URL}/api/retell/tools/save_handoff` | Signature required |

Tunnel only these paths (+ webhook). Localhost is blocked by Retell.

## Controlled audio acceptance plan (later, paid calls only with instruction)

1. Ordinary short questions  
2. Long mid-sentence pauses  
3. Mid-sentence interruptions  
4. Background noise  
5. Pricing questions (no prices spoken)  
6. Busy → callback, not booking confirmation  
7. Opt-out  
8. Expert unavailable / transfer fail  
9. Slow tool / calendar stub response  

Mock tests cannot prove natural speech or live transfer quality.
