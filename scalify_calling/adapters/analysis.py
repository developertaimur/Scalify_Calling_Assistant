"""Call-improvement analysis providers. No fake findings when unconfigured."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Protocol

import httpx
from pydantic import BaseModel, Field, ValidationError, field_validator

from scalify_calling.config import Settings
from scalify_calling.services.transcript_redaction import redact_text, wrap_untrusted_transcript

ALLOWED_CATEGORIES = {
    "repeated_questions",
    "unclear_or_generic_replies",
    "failed_to_answer",
    "missed_clarification",
    "busy_or_objection_handling",
    "incorrect_transfer_or_callback_claim",
    "unsupported_business_claim",
    "opt_out_handling",
}

ALLOWED_SECTIONS = {
    "company_information",
    "services.google_ads",
    "services.meta_ads",
    "services.website_development",
    "services.graphic_design",
    "faqs",
    "allowed_claims",
    "opening_greeting",
    "main_pitch",
    "service_questions",
    "objection_responses",
    "interested_guidance",
    "busy_guidance",
    "callback_guidance",
    "transfer_guidance",
    "begin_message",
}


class SuggestionModel(BaseModel):
    category: str
    evidence_quote: str = Field(min_length=1, max_length=2000)
    evidence_timestamp: str = ""
    timing_available: bool = False
    improvement: str = Field(min_length=1, max_length=2000)
    suggested_replacement: str = Field(min_length=1, max_length=4000)
    explanation: str = Field(min_length=1, max_length=2000)
    knowledge_section: str

    @field_validator("category")
    @classmethod
    def _cat(cls, value: str) -> str:
        if value not in ALLOWED_CATEGORIES:
            raise ValueError(f"unsupported category: {value}")
        return value

    @field_validator("knowledge_section")
    @classmethod
    def _section(cls, value: str) -> str:
        if value not in ALLOWED_SECTIONS:
            raise ValueError(f"unsupported knowledge_section: {value}")
        return value


class AnalysisResultModel(BaseModel):
    suggestions: list[SuggestionModel] = Field(default_factory=list)
    notes: str = ""


@dataclass
class AnalysisOutcome:
    ok: bool
    suggestions: list[dict[str, Any]]
    error_safe: str = ""
    provider: str = "none"


class AnalysisAdapter(Protocol):
    def analyze(self, *, redacted_transcript: str, call_context: dict[str, Any]) -> AnalysisOutcome: ...


class UnconfiguredAnalysisAdapter:
    def analyze(self, *, redacted_transcript: str, call_context: dict[str, Any]) -> AnalysisOutcome:
        return AnalysisOutcome(
            ok=False,
            suggestions=[],
            error_safe="Analysis provider not configured",
            provider="none",
        )


class OpenAICompatibleAnalysisAdapter:
    """Uses OpenAI-compatible chat completions. Credentials stay server-side."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def analyze(self, *, redacted_transcript: str, call_context: dict[str, Any]) -> AnalysisOutcome:
        if not self.settings.analysis_api_key:
            return AnalysisOutcome(
                ok=False,
                suggestions=[],
                error_safe="Analysis provider not configured",
                provider=self.settings.analysis_provider,
            )
        system = (
            "You review outbound sales-assistant call transcripts for prompt/knowledge improvements. "
            "Return JSON only matching the schema. Do not invent quotes. "
            "Do not infer voice tone, interruptions, or latency without timestamps. "
            "If timing is unavailable, set timing_available=false and leave evidence_timestamp empty. "
            "Do not treat politeness or laughter as buying interest. "
            "Do not suggest pricing talk, false human identity, inventing facts, or skipping opt-outs. "
            "This is prompt/knowledge improvement — not model fine-tuning."
        )
        user = {
            "task": "Identify concrete improvement suggestions",
            "call_context": {
                "outcome": call_context.get("outcome"),
                "service": call_context.get("service"),
                "summary": redact_text(str(call_context.get("summary") or "")),
                "timing_available": bool(call_context.get("timing_available")),
            },
            "categories": sorted(ALLOWED_CATEGORIES),
            "knowledge_sections": sorted(ALLOWED_SECTIONS),
            "transcript": wrap_untrusted_transcript(redacted_transcript),
            "output_schema": {
                "suggestions": [
                    {
                        "category": "string",
                        "evidence_quote": "exact quote from transcript",
                        "evidence_timestamp": "string or empty",
                        "timing_available": "boolean",
                        "improvement": "string",
                        "suggested_replacement": "string",
                        "explanation": "string",
                        "knowledge_section": "string",
                    }
                ],
                "notes": "string",
            },
        }
        url = (self.settings.analysis_api_base or "https://api.openai.com/v1").rstrip("/") + "/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.settings.analysis_api_key}",
            "Content-Type": "application/json",
        }
        body = {
            "model": self.settings.analysis_model or "gpt-4.1-mini",
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": json.dumps(user, ensure_ascii=False)},
            ],
        }
        try:
            with httpx.Client(timeout=60.0) as client:
                resp = client.post(url, headers=headers, json=body)
        except httpx.HTTPError:
            return AnalysisOutcome(
                ok=False,
                suggestions=[],
                error_safe="Analysis provider request failed",
                provider=self.settings.analysis_provider,
            )
        if resp.status_code >= 400:
            return AnalysisOutcome(
                ok=False,
                suggestions=[],
                error_safe=f"Analysis provider returned HTTP {resp.status_code}",
                provider=self.settings.analysis_provider,
            )
        try:
            payload = resp.json()
            content = payload["choices"][0]["message"]["content"]
            parsed = json.loads(content)
            model = AnalysisResultModel.model_validate(parsed)
        except (KeyError, IndexError, TypeError, json.JSONDecodeError, ValidationError):
            return AnalysisOutcome(
                ok=False,
                suggestions=[],
                error_safe="Invalid analysis output",
                provider=self.settings.analysis_provider,
            )
        suggestions = [item.model_dump() for item in model.suggestions]
        # Drop suggestions whose evidence quote is not present in redacted transcript.
        filtered = []
        for item in suggestions:
            quote = (item.get("evidence_quote") or "").strip()
            if quote and quote not in redacted_transcript:
                # Allow minor whitespace differences
                compact_q = re.sub(r"\s+", " ", quote)
                compact_t = re.sub(r"\s+", " ", redacted_transcript)
                if compact_q not in compact_t:
                    continue
            if not item.get("timing_available"):
                item["evidence_timestamp"] = ""
            filtered.append(item)
        return AnalysisOutcome(
            ok=True,
            suggestions=filtered,
            provider=self.settings.analysis_provider,
        )


def build_analysis_adapter(settings: Settings) -> AnalysisAdapter:
    provider = (settings.analysis_provider or "none").strip().lower()
    if provider in {"", "none", "stub", "unconfigured"}:
        return UnconfiguredAnalysisAdapter()
    if provider in {"openai", "openai_compatible"}:
        return OpenAICompatibleAnalysisAdapter(settings)
    return UnconfiguredAnalysisAdapter()


def analysis_configured(settings: Settings) -> bool:
    provider = (settings.analysis_provider or "none").strip().lower()
    if provider in {"", "none", "stub", "unconfigured"}:
        return False
    return bool(settings.analysis_api_key)
