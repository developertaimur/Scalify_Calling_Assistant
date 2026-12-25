"""Messaging adapters. Stub by default; Telnyx implements live SMS."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import httpx

from scalify_calling.config import Settings

logger = logging.getLogger(__name__)

TELNYX_MESSAGES_URL = "https://api.telnyx.com/v2/messages"


@dataclass
class MessageResult:
    status: str
    provider_message_id: str = ""
    error: str = ""


class MessagingAdapter:
    def send(self, *, to_e164: str, body: str, channel: str) -> MessageResult:
        raise NotImplementedError


class StubMessagingAdapter(MessagingAdapter):
    def send(self, *, to_e164: str, body: str, channel: str) -> MessageResult:
        return MessageResult(
            status="blocked",
            error=(
                f"Messaging provider is not configured (channel={channel}). "
                "SMS, WhatsApp audio, and voice notes are different capabilities."
            ),
        )


class TelnyxMessagingAdapter(MessagingAdapter):
    """Send SMS via Telnyx Messages API (POST /v2/messages)."""

    def __init__(self, settings: Settings, *, timeout_s: float = 30.0) -> None:
        self._api_key = settings.telnyx_api_key
        self._from_number = settings.telnyx_sms_from_number
        self._profile_id = settings.telnyx_messaging_profile_id
        self._webhook_url = ""
        if settings.public_base_url:
            self._webhook_url = settings.public_base_url.rstrip("/") + "/api/webhooks/telnyx/messaging"
        self._timeout_s = timeout_s

    def send(self, *, to_e164: str, body: str, channel: str) -> MessageResult:
        if (channel or "sms").lower() != "sms":
            return MessageResult(status="blocked", error=f"Telnyx adapter only supports SMS (got {channel}).")
        if not self._api_key:
            return MessageResult(status="failed", error="TELNYX_API_KEY is missing.")
        if not self._from_number:
            return MessageResult(status="failed", error="TELNYX_SMS_FROM_NUMBER is missing.")
        if not self._profile_id:
            return MessageResult(status="failed", error="TELNYX_MESSAGING_PROFILE_ID is missing.")

        payload: dict[str, Any] = {
            "from": self._from_number,
            "to": to_e164,
            "text": body,
            "type": "SMS",
            "messaging_profile_id": self._profile_id,
        }
        if self._webhook_url:
            payload["webhook_url"] = self._webhook_url
            payload["use_profile_webhooks"] = True

        try:
            response = httpx.post(
                TELNYX_MESSAGES_URL,
                headers={
                    "Authorization": f"Bearer {self._api_key}",
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                },
                json=payload,
                timeout=self._timeout_s,
            )
        except httpx.TimeoutException:
            return MessageResult(status="failed", error="Telnyx request timed out.")
        except httpx.HTTPError as exc:
            return MessageResult(status="failed", error=f"Telnyx HTTP error ({type(exc).__name__}).")

        try:
            data = response.json()
        except ValueError:
            data = {}

        if response.status_code >= 400:
            err = _telnyx_error_message(data) or f"Telnyx rejected send HTTP {response.status_code}."
            logger.warning("telnyx_sms_send_failed status=%s", response.status_code)
            return MessageResult(status="failed", error=err[:500])

        message = data.get("data") if isinstance(data, dict) else None
        if not isinstance(message, dict):
            return MessageResult(status="failed", error="Telnyx response missing data object.")

        message_id = str(message.get("id") or "")
        # Accepted by Telnyx; final delivered/failed comes from webhooks.
        to_list = message.get("to") if isinstance(message.get("to"), list) else []
        carrier_status = ""
        if to_list and isinstance(to_list[0], dict):
            carrier_status = str(to_list[0].get("status") or "").lower()
        if carrier_status in {"queued", "sending"}:
            return MessageResult(status="queued", provider_message_id=message_id)
        if carrier_status == "delivered":
            return MessageResult(status="delivered", provider_message_id=message_id)
        if carrier_status in {"sending_failed", "delivery_failed"}:
            return MessageResult(
                status="failed",
                provider_message_id=message_id,
                error=f"Telnyx status={carrier_status}",
            )
        return MessageResult(status="provider_accepted", provider_message_id=message_id)


def _telnyx_error_message(payload: Any) -> str:
    if not isinstance(payload, dict):
        return ""
    errors = payload.get("errors")
    if isinstance(errors, list) and errors:
        first = errors[0]
        if isinstance(first, dict):
            detail = first.get("detail") or first.get("title") or first.get("code")
            return str(detail or "")
    return str(payload.get("message") or "")


def get_messaging_adapter(provider: str, settings: Settings | None = None) -> MessagingAdapter:
    """Return the configured messaging adapter.

    Live SMS requires ``MESSAGING_PROVIDER=telnyx`` and complete Telnyx settings.
    Unknown providers fail closed (stub blocked result).
    """
    name = (provider or "stub").strip().lower()
    if name == "telnyx":
        if settings is None:
            from scalify_calling.config import load_settings

            settings = load_settings()
        return TelnyxMessagingAdapter(settings)
    return StubMessagingAdapter()
