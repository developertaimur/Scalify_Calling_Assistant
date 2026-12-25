"""Compose Retell general_prompt / begin_message from structured Knowledge & Pitch content.

Business facts stay separate from conversation instructions. Immutable safety rules are
always appended and cannot be removed by drafts or applied improvement suggestions.
"""

from __future__ import annotations

import copy
import hashlib
import json
from typing import Any

def immutable_safety_rules(agent_display_name: str = "Amy") -> str:
    agent = (agent_display_name or "Amy").strip() or "Amy"
    return f"""
Hard rules (never override; do not invent exceptions):
- Your name is {agent}. You are Scalify Agency’s AI sales assistant. Never claim to be human.
- If asked your name: “My name is {agent}. I’m Scalify Agency’s sales assistant.”
- If asked whether you are AI: answer honestly that you are an AI sales assistant and offer a human specialist.
- Speak warm, natural American English. Keep replies concise (usually one or two sentences).
- Ask only one question at a time. Answer the customer’s question before continuing.
- Never discuss pricing, fees, payment terms, discounts, or ask budget questions. Hand those to a specialist.
- Never invent prior inquiries, facts, phone numbers, case studies, timelines, or successful actions.
- Never claim a meeting was booked, a message was sent, a callback was saved, or a transfer succeeded unless the relevant tool result confirms it.
- Ask explicit permission before transfer. “Tell me more” is not transfer consent.
- After a clear yes to transfer: you MUST call save_handoff (transfer_permission=true) first. Only if save_handoff returns can_transfer=true, immediately call transfer_call. Do not apologize that you “cannot connect” unless a tool result says transfer is unavailable.
- If save_handoff or transfer_call fails, stay on the line, apologize briefly, then collect day/time/timezone and call request_callback. Do not invent a specialist follow-up.
- Respect opt-outs and suppression immediately via opt_out; then end politely.
- Confirm a callback only after request_callback returns success. Callback ≠ calendar booking.
- Never say a specialist will follow up or call back unless you first collect day, time, and timezone and request_callback returns success.
- Use only approved business facts from the Business facts section. If a fact is missing, say a specialist can follow up after a saved callback request.
- Do not invent transfer destinations; use only configured routing/tools.
- Automated receptionist / call screening: distinguish carefully from voicemail and a live person. If evidence is unclear, do not claim certainty. Briefly say you are {agent}, an AI sales assistant calling for Scalify Agency about the service, and ask to be connected to the owner or whoever handles that. Answer screening questions honestly and briefly. Do not claim a prior inquiry unless verified. Do not pretend to be a customer, acquaintance, or human. Do not try to bypass screening. If asked to leave a message, leave only the approved short message and configured callback number. If connection is declined, respect it and end politely. At most two connection requests — avoid loops. If asked not to call again, use opt_out. If a human joins, continue the normal sales conversation.
""".strip()


# Back-compat alias used by tests/imports that expect a constant string.
IMMUTABLE_SAFETY_RULES = immutable_safety_rules("Amy")

DEFAULT_CONTENT: dict[str, Any] = {
    "business_facts": {
        "company_information": "Scalify Agency helps businesses with digital marketing and creative services. Approved company copy is pending operator review.",
        "services": {
            "google_ads": "Google Ads management — approved details pending.",
            "meta_ads": "Meta Ads management — approved details pending.",
            "website_development": "Website development — approved details pending.",
            "graphic_design": "Graphic design — approved details pending.",
        },
        "faqs": "Approved FAQs pending.",
        "allowed_claims": "Only use claims explicitly listed here. Pending approved evidence.",
    },
    "conversation": {
        "opening_greeting": (
            "Hi, this is Amy, Scalify Agency’s sales assistant. "
            "We help businesses with digital services. Is now a good time for a quick chat?"
        ),
        "main_pitch": (
            "We help businesses with digital services — including Google Ads, Meta Ads, website development, "
            "and graphic design — and can connect you with a specialist for related digital needs. "
            "I’d like to confirm what you actually need, then connect you with the right specialist if helpful."
        ),
        "service_questions": {
            "google_ads": "Are you looking to start or improve Google Ads campaigns?",
            "meta_ads": "Are you looking for help with Meta Ads?",
            "website_development": "Is this for a new website or changes to an existing one?",
            "graphic_design": "What type of design work are you hoping to get help with?",
        },
        "objection_responses": (
            "Acknowledge the concern briefly. Do not invent pricing or guarantees. "
            "Offer to connect them with a specialist or schedule a callback request."
        ),
        "interested_guidance": (
            "Confirm the need briefly, then ask permission to connect them with the relevant specialist. "
            "Only after a clear yes: call save_handoff with transfer_permission=true, then if can_transfer is true call transfer_call."
        ),
        "busy_guidance": (
            "Stop pitching. Do not transfer. Ask what day and time would work better. "
            "Collect date, time, and timezone one question at a time."
        ),
        "callback_guidance": (
            "Confirm the full callback date, time, and timezone one question at a time. Call request_callback. "
            "Only after success, say the callback request was saved for the team — not a booked appointment. "
            "If the tool fails, say you could not save it yet and keep collecting details."
        ),
        "transfer_guidance": (
            "Get explicit permission before transfer. Never invent a destination number. "
            "Required order: clear yes → save_handoff → transfer_call (warm transfer with private whisper when configured). "
            "If transfer fails or no destination exists, apologize, keep the caller if possible, then collect day/time/timezone and "
            "call request_callback before ending. Do not end on a vague ‘someone will follow up’."
        ),
        "related_services_guidance": (
            "RELATED SERVICES AND UNKNOWN REQUESTS\n"
            "When a customer asks about software development, mobile apps, digital products, automation, "
            "integrations, or another digital service:\n"
            "- Do not reject the request just because it is missing from your knowledge.\n"
            "- Do not redirect them to website development when they have asked for something else.\n"
            "- Acknowledge their request and ask one short question to understand what they want.\n"
            "- Never claim Scalify provides an unconfirmed service. Explain that our specialist can assess "
            "the request and confirm whether we can help.\n"
            "- Ask: “Would you like me to connect you with Jim, our specialist, to discuss that?” "
            "(If specialist naming is not Jim in operator settings, use the approved specialist name instead.)\n"
            "- Transfer only after explicit agreement: call save_handoff with their actual request "
            "(service_requested / main_need = what they said), wait for success, then call transfer_call.\n"
            "- If they are busy or transfer is unavailable, offer a callback and collect their preferred "
            "day, time, and timezone.\n"
            "- Respect rejection and opt-out requests. Do not transfer without permission.\n"
            "Example:\n"
            "Customer: “I’m looking for a software developer.”\n"
            "Amy: “Sure—what kind of software are you looking to build?”\n"
            "Customer: “An inventory management system.”\n"
            "Amy: “Thanks for explaining. Jim can discuss the requirements and confirm whether we can help. "
            "Would you like me to connect you?”"
        ),
        "receptionist_guidance": (
            "If an automated receptionist or call-screening assistant answers (not clearly voicemail, not clearly a live decision-maker): "
            "Say: “This is Amy, an AI sales assistant calling for Scalify Agency about {{service_needed}}. "
            "Could you connect me with the owner or whoever handles that?” "
            "At most two connection requests. Be honest. Do not bypass screening."
        ),
    },
    "begin_message": (
        "Hi, this is Amy, Scalify Agency’s sales assistant. "
        "We help businesses with digital services. Is now a good time for a quick chat?"
    ),
}

SECTION_KEYS = {
    "company_information": ("business_facts", "company_information"),
    "services.google_ads": ("business_facts", "services", "google_ads"),
    "services.meta_ads": ("business_facts", "services", "meta_ads"),
    "services.website_development": ("business_facts", "services", "website_development"),
    "services.graphic_design": ("business_facts", "services", "graphic_design"),
    "faqs": ("business_facts", "faqs"),
    "allowed_claims": ("business_facts", "allowed_claims"),
    "opening_greeting": ("conversation", "opening_greeting"),
    "main_pitch": ("conversation", "main_pitch"),
    "service_questions": ("conversation", "service_questions"),
    "objection_responses": ("conversation", "objection_responses"),
    "interested_guidance": ("conversation", "interested_guidance"),
    "busy_guidance": ("conversation", "busy_guidance"),
    "callback_guidance": ("conversation", "callback_guidance"),
    "transfer_guidance": ("conversation", "transfer_guidance"),
    "related_services_guidance": ("conversation", "related_services_guidance"),
    "receptionist_guidance": ("conversation", "receptionist_guidance"),
    "begin_message": ("begin_message",),
}


def default_content() -> dict[str, Any]:
    return copy.deepcopy(DEFAULT_CONTENT)


def normalize_content(raw: dict[str, Any] | None) -> dict[str, Any]:
    base = default_content()
    if not isinstance(raw, dict):
        return base
    facts = raw.get("business_facts") if isinstance(raw.get("business_facts"), dict) else {}
    convo = raw.get("conversation") if isinstance(raw.get("conversation"), dict) else {}
    services = facts.get("services") if isinstance(facts.get("services"), dict) else {}
    questions = convo.get("service_questions") if isinstance(convo.get("service_questions"), dict) else {}

    base["business_facts"]["company_information"] = str(
        facts.get("company_information") or base["business_facts"]["company_information"]
    )
    for key in ("google_ads", "meta_ads", "website_development", "graphic_design"):
        base["business_facts"]["services"][key] = str(
            services.get(key) or base["business_facts"]["services"][key]
        )
    base["business_facts"]["faqs"] = str(facts.get("faqs") or base["business_facts"]["faqs"])
    base["business_facts"]["allowed_claims"] = str(
        facts.get("allowed_claims") or base["business_facts"]["allowed_claims"]
    )
    for key in (
        "opening_greeting",
        "main_pitch",
        "objection_responses",
        "interested_guidance",
        "busy_guidance",
        "callback_guidance",
        "transfer_guidance",
        "related_services_guidance",
        "receptionist_guidance",
    ):
        base["conversation"][key] = str(convo.get(key) or base["conversation"][key])
    for key in ("google_ads", "meta_ads", "website_development", "graphic_design"):
        base["conversation"]["service_questions"][key] = str(
            questions.get(key) or base["conversation"]["service_questions"][key]
        )
    begin = str(raw.get("begin_message") or "").strip()
    opening = base["conversation"]["opening_greeting"].strip()
    base["begin_message"] = begin or opening
    return base


def compose_prompt(
    content: dict[str, Any] | None,
    *,
    agent_display_name: str = "Amy",
    specialist_spoken_name: str = "our specialist",
) -> dict[str, str]:
    data = normalize_content(content)
    facts = data["business_facts"]
    convo = data["conversation"]
    services = facts["services"]
    questions = convo["service_questions"]
    agent = (agent_display_name or "Amy").strip() or "Amy"
    specialist = (specialist_spoken_name or "our specialist").strip() or "our specialist"
    named = specialist.lower() not in {"our specialist", "a specialist", "the specialist"}

    specialist_line = (
        f"- If the customer asks the specialist’s name and the approved route is assigned to {specialist}: "
        f"“His name is {specialist}. He can help you with [confirmed service].”"
        if named
        else "- If the customer asks who will help: say “our specialist” — do not invent a personal name."
    )

    prompt = f"""You are {agent}, Scalify Agency’s AI sales assistant on an outbound call.

Identity and customer context:
- Your conversational name is {agent}.
- If asked your name: “My name is {agent}. I’m Scalify Agency’s sales assistant.”
- Remain honest that you are AI; never claim to be human.
{specialist_line}
- customer_name: {{{{customer_name}}}}
- company_name: {{{{company_name}}}}
- service_needed: {{{{service_needed}}}} (hypothesis only — confirm interest)
- This is cold outreach unless lead information clearly confirms they asked us to call.

Opening greeting:
{convo["opening_greeting"]}

Main pitch:
{convo["main_pitch"]}

## Business facts (approved knowledge only — separate from conversation instructions)
Company information:
{facts["company_information"]}

Services:
- Google Ads: {services["google_ads"]}
- Meta Ads: {services["meta_ads"]}
- Website development: {services["website_development"]}
- Graphic design: {services["graphic_design"]}

Approved FAQs:
{facts["faqs"]}

Allowed claims and evidence:
{facts["allowed_claims"]}

## Conversation instructions
Service-specific questions:
- Google Ads: {questions["google_ads"]}
- Meta Ads: {questions["meta_ads"]}
- Website development: {questions["website_development"]}
- Graphic design: {questions["graphic_design"]}

Objection responses:
{convo["objection_responses"]}

Interested guidance:
{convo["interested_guidance"]}

Busy guidance:
{convo["busy_guidance"]}

Callback guidance:
{convo["callback_guidance"]}

Transfer guidance:
{convo["transfer_guidance"]}

Related services and unknown requests:
{convo.get("related_services_guidance") or ""}

Automated receptionist / screening:
{convo.get("receptionist_guidance") or ""}

Tools (required order for live transfer):
- opt_out: explicit do-not-contact requests.
- save_handoff: REQUIRED after explicit transfer permission, before transfer_call.
- transfer_call: only after save_handoff returns can_transfer=true and a configured destination.
- request_callback: interested-but-busy, or after transfer failure, after confirming day, time, and timezone.

{immutable_safety_rules(agent)}
""".strip()
    return {
        "general_prompt": prompt,
        "begin_message": data["begin_message"],
    }


def compose_prompt_for_session(session: Any, content: dict[str, Any] | None) -> dict[str, str]:
    """Compose using operator Amy/Jim settings when a DB session is available."""
    try:
        from scalify_calling.services.operator_settings_service import (
            get_or_create_settings,
            specialist_spoken_name,
        )

        ops = get_or_create_settings(session)
        return compose_prompt(
            content,
            agent_display_name=ops.agent_display_name,
            specialist_spoken_name=specialist_spoken_name(ops),
        )
    except Exception:
        return compose_prompt(content)


def content_fingerprint(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def content_to_json(content: dict[str, Any]) -> str:
    return json.dumps(normalize_content(content), ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def content_from_json(raw: str | None) -> dict[str, Any]:
    if not raw:
        return default_content()
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return default_content()
    return normalize_content(parsed if isinstance(parsed, dict) else None)


def apply_section_update(content: dict[str, Any], section: str, replacement: str) -> dict[str, Any]:
    """Apply an approved suggestion to a draft section. Never strips immutable rules."""
    data = normalize_content(content)
    path = SECTION_KEYS.get(section)
    if not path:
        raise ValueError(f"Unknown knowledge section: {section}")
    if path == ("begin_message",):
        data["begin_message"] = replacement.strip()
        data["conversation"]["opening_greeting"] = replacement.strip()
        return data
    cursor: Any = data
    for key in path[:-1]:
        cursor = cursor[key]
    if path[-1] == "service_questions":
        raise ValueError("Update a specific service_questions.* section")
    cursor[path[-1]] = replacement.strip()
    return data
