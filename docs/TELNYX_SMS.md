# Telnyx SMS (missed-call follow-up)

Scalify schedules missed-call SMS from Retell webhooks and sends only from the worker. Voicemail leave-message stays on Retell; SMS is separate.

## Behavior

| Call outcome | SMS |
| --- | --- |
| Voicemail detected (`voicemail_reached`) | Retell leaves personalized voicemail; one SMS scheduled after the configured delay (default **2 minutes**) when `allow_sms_after_voicemail` is on |
| No answer (`dial_no_answer`) | One SMS after delay; never claims voicemail was left |
| Answered / connected | No missed-call SMS (pending SMS cancelled) |
| Failures (e.g. `telephony_provider_permission_denied`) | No SMS |

Live SMS stays off until Telnyx config is complete and `TELNYX_SMS_SENDER_READY=true`. With `DRY_RUN=true`, scheduled messages are labeled `[SIMULATED]` and never hit Telnyx.

## Environment variables

| Variable | Purpose |
| --- | --- |
| `MESSAGING_PROVIDER` | `telnyx` for live SMS; `stub` disables |
| `TELNYX_API_KEY` | API key (never put in frontend or chat) |
| `TELNYX_MESSAGING_PROFILE_ID` | Messaging profile UUID |
| `TELNYX_SMS_FROM_NUMBER` | SMS sender, intended `+17869848504` |
| `TELNYX_PUBLIC_KEY` | Ed25519 public key for webhook signature verify |
| `TELNYX_SMS_SENDER_READY` | `true` only after you confirm the From number is SMS-capable and on the profile |
| `SMS_CALLBACK_NUMBER` | Number in message text (default `+13472014234`). **Not** the SMS From |
| `PUBLIC_BASE_URL` | HTTPS base for webhooks |
| `DRY_RUN` | `true` = simulate SMS only |
| `TEST_ALLOWED_NUMBERS` | Live SMS destinations fail closed outside this list |

## Public messaging webhook URL

```
{PUBLIC_BASE_URL}/api/webhooks/telnyx/messaging
```

Example with the current tunnel style:

```
https://<your-trycloudflare-host>/api/webhooks/telnyx/messaging
```

Expose that path through the local webhook proxy (`scripts/webhook_tunnel_proxy.py`) or your reverse proxy. Retell webhook path stays separate.

## Telnyx Mission Control steps (manual)

1. Open **Messaging** → **Messaging Profiles** (create or select one).
2. Assign **`+17869848504`** to the profile.
3. Confirm the number supports **SMS** (complete 10DLC / brand / campaign registration if Telnyx requires it for US A2P). Do not purchase numbers from this app.
4. Set the profile (or number) webhook to  
   `{PUBLIC_BASE_URL}/api/webhooks/telnyx/messaging`  
   for inbound and delivery events.
5. Copy **API V2 key**, **Messaging Profile ID**, and account **public key** (Ed25519) into `.env`.
6. Set `MESSAGING_PROVIDER=telnyx`, `TELNYX_SMS_FROM_NUMBER=+17869848504`, `SMS_CALLBACK_NUMBER=+13472014234`.
7. After verifying SMS capability in Telnyx, set `TELNYX_SMS_SENDER_READY=true`.
8. Restart backend + worker. Keep `DRY_RUN=true` until you intentionally allow one allowlisted test SMS.
9. In Scalify **SMS** settings: delay **2**, recipient-local hours (default 9–17), enable missed-call SMS only when the page shows live-ready (or use DRY_RUN simulation).

## Statuses shown in the dashboard

`scheduled` → `queued` / `provider_accepted` → `delivered` or `failed` (plus `simulated` under DRY_RUN, `cancelled` on opt-out/connect).

Inbound **STOP** (and common synonyms) suppress the number and cancel queued missed-call SMS immediately.
