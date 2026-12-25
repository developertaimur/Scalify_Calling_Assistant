# Retell voicemail (Scalify + manual Retell settings)

**This repo does not rewrite the live Retell agent.** Scalify saves voicemail policy locally and, when ready, passes a **per-call** `agent_override.agent.voicemail_option` on `create_phone_call`.

## Retell behaviour (official)

- Voicemail detection runs in the **first 3 minutes after the call connects**.
- Outcome field: `disconnection_reason = voicemail_reached` (distinct from unanswered `dial_no_answer` / `not_connected`).
- Actions: hang up, or leave a message (`static_text` or `prompt`). Static text supports placeholders; Scalify renders the full sentence server-side before override.

## Exact settings to apply in Retell (dashboard)

Scalify does **not** rewrite the live agent. Apply these manually:

1. Open the Scalify **Single-Prompt** agent → **Call settings**.
2. Enable **Voicemail Detection** (runs only in the first 3 minutes after connect).
3. Choose **Leave a message if reaching voicemail** (not Hang up — Scalify overrides the spoken text per call when ready).
4. Message type: **Static Sentence** as agent-level fallback. Scalify still sends a full rendered `static_text` via per-call `agent_override` when voicemail is ready. Fallback example (no invented callback):  
   `Hi, this is Scalify Agency's sales assistant. Please call our team back at your earliest convenience. Thank you.`
5. Do **not** use the outbound caller ID as a callback number unless that number is verified to accept inbound callbacks. Configure the callback only in Scalify Settings → Voicemail.
6. Keep AI disclosure in the main agent prompt (`RETELL_PROMPT_DRAFT.md` v2): identify as Scalify Agency’s AI / sales assistant; never claim to be human. Voicemail templates already identify as “Scalify Agency’s sales assistant.”
7. **Save / publish** the agent version in Retell.
8. In Scalify **Settings → Voicemail**: set a verified business **callback E.164**, enable voicemail, edit templates if needed. Until a callback is saved, Scalify forces **hangup** on voicemail (`voicemail_option.action.type = hangup`) even if Retell is set to leave a message.
9. Outcome to expect after detection: `disconnection_reason = voicemail_reached` (distinct from unanswered `dial_no_answer` / `not_connected`).

## Saved in Scalify vs applied to Retell

| Layer | What happens |
| --- | --- |
| Scalify DB `voicemail_policies` | Enable flag, callback number, cold/inquiry templates, SMS-after-voicemail |
| Outbound `create_phone_call` | If ready → `static_text` with rendered message; else → `hangup` |
| Retell agent config | **Manual** Call settings above; not auto-patched by this app |

## Lead field

- `inquiry_confirmed` defaults **false**. Never set true just because `service_needed` is filled. Use the inquiry template only when this flag is explicitly true.

## SMS coordination (dual follow-up)

- **Detection** (`voicemail_detected`): set when Retell reports `voicemail_reached`.
- **Left** (`voicemail_left`): set only when a personalized message was prepared for that call (Scalify ready + callback). Hangup-without-message does not mark left.
- **No-answer** (`dial_no_answer`): SMS only; never marks voicemail delivered.
- **After voicemail**: when `allow_sms_after_voicemail` is on (default), schedule **one** delayed missed-call SMS (default delay **10 minutes**, editable on SMS settings). Consent, opt-out, hours, cooldown, duplicates, and cancel-on-connect/reply still apply.
- Worker must be running to send; webhook only schedules.
