"""Retell SDK adapter.

Call creation uses client.call.create_phone_call (POST /v2/create-phone-call).
Status refresh uses client.call.retrieve (GET /v2/get-call/{call_id}).
Webhook checks use Retell.verify on the exact raw body.

retell-sdk 6.2.15 already forces max_retries=0 inside create_phone_call.
This gateway also passes max_retries=0 and does not retry after an ambiguous error.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Any

import retell
from retell import Retell

from scalify_calling.config import Settings
from scalify_calling.constants import DYNAMIC_VARIABLE_NAMES

_UNSET = object()


@dataclass(frozen=True)
class ProviderFailure:
    disposition: str
    category: str
    detail: str


class GatewayError(Exception):
    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


def build_dynamic_variables(lead: Any) -> dict[str, str]:
    company = (lead.company or "").strip() or "not provided"
    service = (lead.service_needed or "").strip() or "not provided"
    values = {
        "customer_name": _clip(lead.name),
        "company_name": _clip(company),
        "service_needed": _clip(service),
    }
    return {key: values[key] for key in DYNAMIC_VARIABLE_NAMES}


def _clip(value: str) -> str:
    text = " ".join((value or "").split())
    return text[:240]


class RetellGateway:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._client_instance: Retell | None = None

    def _client(self) -> Retell:
        if not self.settings.retell_api_key:
            raise GatewayError("RETELL_API_KEY is not configured.")
        if self._client_instance is None:
            self._client_instance = Retell(
                api_key=self.settings.retell_api_key,
                max_retries=0,
                timeout=30.0,
            )
        return self._client_instance

    def create_phone_call(
        self,
        *,
        from_number: str,
        to_number: str,
        idempotency_key: str,
        lead_id: int,
        call_attempt_id: str,
        variables: dict[str, str],
        agent_id: str,
        agent_override: dict | None = None,
    ) -> Any:
        if self.settings.dry_run:
            raise GatewayError("Refusing to create a call while DRY_RUN is true.")
        unexpected = set(variables) - set(DYNAMIC_VARIABLE_NAMES)
        if unexpected:
            raise GatewayError("Refusing to send unconfigured prompt variables.")
        client = self._client()
        kwargs: dict[str, Any] = {
            "from_number": from_number,
            "to_number": to_number,
            "override_agent_id": agent_id,
            # Use the most recently published agent version for outbound calls.
            "override_agent_version": "latest_published",
            "idempotency_key": idempotency_key,
            "metadata": {
                "lead_id": str(lead_id),
                "call_attempt_id": call_attempt_id,
            },
            "retell_llm_dynamic_variables": variables,
            "honor_internal_dnc": True,
            "max_retries": 0,
            "timeout": 30.0,
        }
        if agent_override is not None:
            kwargs["agent_override"] = agent_override
        return client.call.create_phone_call(**kwargs)

    def retrieve_agent(self, agent_id: str) -> Any:
        return self._client().agent.retrieve(agent_id, max_retries=0, timeout=30.0)

    def retrieve_llm(self, llm_id: str) -> Any:
        return self._client().llm.retrieve(llm_id, max_retries=0, timeout=30.0)

    def update_llm(self, llm_id: str, **fields: Any) -> Any:
        """Patch Retell LLM. Only provided fields are sent so tools/model/etc. are preserved."""
        clean = {key: value for key, value in fields.items() if value is not None}
        return self._client().llm.update(llm_id, max_retries=0, timeout=45.0, **clean)

    def create_draft_agent_version(self, agent_id: str) -> str:
        """Create an unpublished agent version from the current published base (required before LLM edits)."""
        client = self._client()
        agent = as_mapping(self.retrieve_agent(agent_id))
        if not agent.get("is_published"):
            return "" if agent.get("version") is None else str(agent.get("version"))
        try:
            base_version = int(agent.get("version"))
        except (TypeError, ValueError) as exc:
            raise GatewayError("Cannot create draft agent version without a numeric base version.") from exc
        create = getattr(client.agent, "create_version", None) or getattr(
            client.agent, "create_agent_version", None
        )
        if not callable(create):
            raise GatewayError("Retell SDK does not support create_version.")
        created = create(agent_id, base_version=base_version, max_retries=0, timeout=45.0)
        version = object_value(created, "version")
        return "" if version is None else str(version)

    def create_and_publish_agent_version(self, agent_id: str) -> str:
        """Publish the current agent version so outbound latest_published picks up LLM edits.

        Callers that need to patch a published LLM must create a draft version first
        (see ``create_draft_agent_version``); Retell rejects updates to a published LLM.
        """
        client = self._client()
        agent = as_mapping(self.retrieve_agent(agent_id))
        try:
            to_publish_int = int(agent.get("version"))
        except (TypeError, ValueError) as exc:
            raise GatewayError("Cannot publish Retell agent without a numeric version.") from exc
        if agent.get("is_published"):
            return str(to_publish_int)
        publish = getattr(client.agent, "publish", None) or getattr(
            client.agent, "publish_agent_version", None
        )
        if not callable(publish):
            raise GatewayError("Retell SDK does not support agent publish.")
        publish(
            agent_id,
            version=to_publish_int,
            version_title="Scalify Knowledge & Pitch publish",
            max_retries=0,
            timeout=60.0,
        )
        return str(to_publish_int)

    def retrieve_call(self, call_id: str) -> Any:
        # Read-only. This does not create a call. Simulation mode can still refresh
        # a previously stored live attempt when an API key is configured.
        return self._client().call.retrieve(call_id, max_retries=0, timeout=30.0)

    def stop_call(self, call_id: str) -> None:
        """Stop an ongoing Retell call (POST /v2/stop-call/{call_id})."""
        if not call_id or not str(call_id).strip():
            raise GatewayError("Cannot stop a call without a Retell call id.")
        self._client().call.stop(str(call_id).strip(), max_retries=0, timeout=30.0)

    def classify_webhook_signature(self, raw_body: str, signature: str | None) -> str:
        """Return a safe reason code for webhook auth (never includes secrets)."""
        if not self.settings.retell_api_key:
            return "missing_server_configuration"
        if signature is None or not str(signature).strip():
            return "missing_signature"
        sig = str(signature).strip()
        match = re.fullmatch(r"v=(\d+),d=([0-9a-f]{64})", sig)
        if not match:
            return "invalid_signature_format"
        try:
            poststamp = int(match.group(1))
        except ValueError:
            return "invalid_signature_format"
        skew_ms = abs(int(time.time() * 1000) - poststamp)
        if skew_ms > 5 * 60 * 1000:
            return "invalid_signature_timestamp"
        try:
            # Official SDK: verify(raw body string, api_key, signature). Never re-serialize JSON.
            result = self._client().verify(
                raw_body,
                api_key=self.settings.retell_api_key,
                signature=sig,
            )
        except Exception:
            return "invalid_signature"
        return "verified" if result else "invalid_signature"

    def verify_webhook(self, raw_body: str, signature: str | None) -> bool:
        return self.classify_webhook_signature(raw_body, signature) == "verified"


def describe_provider_error(exc: BaseException, api_key: str) -> ProviderFailure:
    redacted = _redact(str(exc), api_key).lower()
    if isinstance(exc, retell.APIConnectionError):
        return ProviderFailure(
            "uncertain",
            "network_failure",
            "Retell did not confirm whether the call was created. It was stored and was not retried automatically.",
        )
    status = getattr(exc, "status_code", None)
    if not isinstance(status, int):
        return ProviderFailure(
            "uncertain",
            "network_failure",
            "Retell did not confirm whether the call was created. It was stored and was not retried automatically.",
        )
    if status >= 500 or status == 409:
        return ProviderFailure(
            "uncertain",
            "provider_error",
            "Retell returned an unclear result. This attempt was stored and was not retried automatically.",
        )
    if status == 401:
        return ProviderFailure(
            "failed",
            "authentication_failed",
            "Retell rejected the API key.",
        )
    if status == 402 or _mentions_credit(redacted):
        return ProviderFailure(
            "failed",
            "insufficient_credits",
            "Retell reported a payment or credit problem.",
        )
    if status == 429:
        return ProviderFailure(
            "failed",
            "rate_limited",
            "Retell rate limit reached. This attempt was not retried.",
        )
    if status == 404:
        return ProviderFailure(
            "failed",
            "not_found",
            "Retell could not find the agent, number, or call.",
        )
    if status in {400, 422}:
        if any(word in redacted for word in ("destination", "country", "unsupported", "international")):
            return ProviderFailure(
                "failed",
                "unsupported_destination",
                "Retell rejected the destination. Confirm that this originating number can call that country.",
            )
        if any(word in redacted for word in ("phone", "e.164", "e164", "invalid number")):
            return ProviderFailure(
                "failed",
                "invalid_phone",
                "Retell rejected the phone number.",
            )
        return ProviderFailure(
            "failed",
            "rejected_request",
            "Retell rejected the call request. Check the agent id and originating number.",
        )
    return ProviderFailure(
        "failed",
        "rejected_request",
        "Retell rejected the call request.",
    )


def _mentions_credit(text: str) -> bool:
    return any(word in text for word in ("credit", "payment", "insufficient", "fund", "balance"))


def _redact(text: str, api_key: str) -> str:
    if api_key and api_key in text:
        return text.replace(api_key, "[redacted]")
    return text


def object_value(payload: Any, key: str, default: Any = None) -> Any:
    if payload is None:
        return default
    if isinstance(payload, dict):
        return payload.get(key, default)
    value = getattr(payload, key, _UNSET)
    if value is _UNSET:
        return default
    return value


def as_mapping(payload: Any) -> dict[str, Any]:
    if payload is None:
        return {}
    if isinstance(payload, dict):
        return payload
    data = getattr(payload, "model_dump", None)
    if callable(data):
        dumped = data()
        if isinstance(dumped, dict):
            return dumped
    keys = (
        "call_id",
        "call_status",
        "start_timestamp",
        "end_timestamp",
        "duration_ms",
        "disconnection_reason",
        "transcript",
        "transcript_object",
        "recording_url",
        "call_analysis",
        "metadata",
        "agent_version",
        "agent_id",
        "response_engine",
        "general_prompt",
        "begin_message",
        "general_tools",
        "last_modification_timestamp",
        "llm_id",
        "version",
        "webhook_url",
    )
    return {key: object_value(payload, key) for key in keys if object_value(payload, key) is not None}
