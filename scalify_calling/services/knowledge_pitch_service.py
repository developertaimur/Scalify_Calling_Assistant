"""Knowledge & Pitch draft, preview, compare, version history, and Retell publish."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from scalify_calling.config import Settings
from scalify_calling.models import KnowledgePitchVersion, KnowledgePitchWorkspace, UserAccount
from scalify_calling.retell_gateway import as_mapping, object_value
from scalify_calling.services.prompt_composer import (
    apply_section_update,
    compose_prompt,
    content_fingerprint,
    content_from_json,
    content_to_json,
    default_content,
    normalize_content,
)
from scalify_calling.timeutil import utcnow


def _actor(user: UserAccount | None) -> str:
    if user is None:
        return "system"
    return user.username or f"user:{user.id}"


def get_or_create_workspace(session: Session) -> KnowledgePitchWorkspace:
    ws = session.get(KnowledgePitchWorkspace, 1)
    if ws is not None:
        if not (ws.draft_content_json or "").strip() or ws.draft_content_json == "{}":
            ws.draft_content_json = content_to_json(default_content())
            ws.updated_at = utcnow()
            session.flush()
        return ws
    ws = KnowledgePitchWorkspace(
        id=1,
        draft_content_json=content_to_json(default_content()),
        publish_status="draft",
        updated_at=utcnow(),
    )
    session.add(ws)
    session.flush()
    return ws


def workspace_public(session: Session, settings: Settings, ws: KnowledgePitchWorkspace) -> dict[str, Any]:
    content = content_from_json(ws.draft_content_json)
    from scalify_calling.services.prompt_composer import compose_prompt_for_session

    composed = compose_prompt_for_session(session, content)
    published = None
    if ws.published_version_id:
        published = session.get(KnowledgePitchVersion, ws.published_version_id)
    status = ws.publish_status
    # Never claim Published unless a version was remotely verified.
    if status == "published" and (published is None or not published.remote_verified):
        status = "draft"
    return {
        "publish_status": status,
        "publish_error": ws.publish_error,
        "conflict_detected": ws.conflict_detected,
        "conflict_detail": ws.conflict_detail,
        "draft": {
            "content": content,
            "generated_prompt": composed["general_prompt"],
            "begin_message": composed["begin_message"],
            "updated_at": ws.draft_updated_at.isoformat() if ws.draft_updated_at else None,
            "updated_by": ws.draft_updated_by,
        },
        "published": None
        if published is None or not published.remote_verified
        else {
            "version_id": published.id,
            "version_number": published.version_number,
            "content": content_from_json(published.content_json),
            "generated_prompt": published.generated_prompt,
            "begin_message": published.begin_message,
            "published_at": published.published_at.isoformat() if published.published_at else None,
            "published_by": published.published_by,
            "retell_agent_version": published.retell_agent_version,
            "retell_llm_id": published.retell_llm_id,
            "remote_verified": published.remote_verified,
        },
        "voicemail_note": "Voicemail templates live under Settings → Voicemail; they are not duplicated here.",
        "outbound_version_policy": "latest_published",
        "outbound_version_note": (
            "Outbound create_phone_call uses override_agent_version=latest_published so calls "
            "use the most recently published Retell agent version, not an unpublished draft."
        ),
        "retell_agent_configured": bool(settings.retell_agent_id and settings.retell_api_key),
    }


def save_draft(
    session: Session,
    content: dict[str, Any],
    user: UserAccount | None,
) -> KnowledgePitchWorkspace:
    ws = get_or_create_workspace(session)
    if ws.publish_status == "publishing":
        raise ValueError("Cannot edit draft while publishing.")
    normalized = normalize_content(content)
    ws.draft_content_json = content_to_json(normalized)
    ws.draft_updated_at = utcnow()
    ws.draft_updated_by = _actor(user)
    if ws.publish_status not in {"publishing"}:
        # Keep failed/published labels until next successful publish; draft edits stay draft-like.
        if ws.publish_status == "failed":
            pass
        elif ws.publish_status == "published":
            ws.publish_status = "draft"
        else:
            ws.publish_status = "draft"
        ws.publish_error = ""
    ws.updated_at = utcnow()
    session.flush()
    return ws


def clear_draft(session: Session, user: UserAccount | None) -> KnowledgePitchWorkspace:
    ws = get_or_create_workspace(session)
    if ws.publish_status == "publishing":
        raise ValueError("Cannot clear draft while publishing.")
    if ws.published_version_id:
        published = session.get(KnowledgePitchVersion, ws.published_version_id)
        if published and published.remote_verified:
            ws.draft_content_json = published.content_json
        else:
            ws.draft_content_json = content_to_json(default_content())
    else:
        ws.draft_content_json = content_to_json(default_content())
    ws.draft_updated_at = utcnow()
    ws.draft_updated_by = _actor(user)
    ws.publish_status = "draft"
    ws.publish_error = ""
    ws.conflict_detected = False
    ws.conflict_detail = ""
    ws.updated_at = utcnow()
    session.flush()
    return ws


def preview(session: Session) -> dict[str, str]:
    from scalify_calling.services.prompt_composer import compose_prompt_for_session

    ws = get_or_create_workspace(session)
    return compose_prompt_for_session(session, content_from_json(ws.draft_content_json))


def compare(session: Session) -> dict[str, Any]:
    from scalify_calling.services.prompt_composer import compose_prompt_for_session

    ws = get_or_create_workspace(session)
    draft = compose_prompt_for_session(session, content_from_json(ws.draft_content_json))
    published_prompt = ""
    published_begin = ""
    if ws.published_version_id:
        published = session.get(KnowledgePitchVersion, ws.published_version_id)
        if published and published.remote_verified:
            published_prompt = published.generated_prompt
            published_begin = published.begin_message
    return {
        "draft_prompt": draft["general_prompt"],
        "draft_begin_message": draft["begin_message"],
        "published_prompt": published_prompt,
        "published_begin_message": published_begin,
        "has_published": bool(published_prompt),
        "prompts_differ": draft["general_prompt"] != published_prompt,
        "begin_messages_differ": draft["begin_message"] != published_begin,
    }


def list_versions(session: Session) -> list[dict[str, Any]]:
    rows = session.scalars(
        select(KnowledgePitchVersion).order_by(KnowledgePitchVersion.version_number.desc())
    ).all()
    return [
        {
            "id": row.id,
            "version_number": row.version_number,
            "kind": row.kind,
            "remote_verified": row.remote_verified,
            "note": row.note,
            "created_by": row.created_by,
            "published_by": row.published_by,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "published_at": row.published_at.isoformat() if row.published_at else None,
            "retell_agent_version": row.retell_agent_version,
        }
        for row in rows
    ]


def restore_version_as_draft(
    session: Session,
    version_id: int,
    user: UserAccount | None,
) -> KnowledgePitchWorkspace:
    version = session.get(KnowledgePitchVersion, version_id)
    if version is None:
        raise ValueError("Version not found.")
    ws = get_or_create_workspace(session)
    if ws.publish_status == "publishing":
        raise ValueError("Cannot restore while publishing.")
    ws.draft_content_json = version.content_json
    ws.draft_updated_at = utcnow()
    ws.draft_updated_by = _actor(user)
    ws.publish_status = "draft"
    ws.publish_error = ""
    ws.updated_at = utcnow()
    session.flush()
    return ws


def apply_text_to_draft_section(
    session: Session,
    *,
    section: str,
    replacement: str,
    user: UserAccount | None,
) -> KnowledgePitchWorkspace:
    ws = get_or_create_workspace(session)
    if ws.publish_status == "publishing":
        raise ValueError("Cannot edit draft while publishing.")
    content = content_from_json(ws.draft_content_json)
    updated = apply_section_update(content, section, replacement)
    return save_draft(session, updated, user)


def current_published_stamp(session: Session) -> dict[str, str | int | None]:
    ws = get_or_create_workspace(session)
    if not ws.published_version_id:
        return {"prompt_version_label": "unknown", "knowledge_pitch_version_id": None, "retell_agent_version": ""}
    version = session.get(KnowledgePitchVersion, ws.published_version_id)
    if version is None or not version.remote_verified:
        return {"prompt_version_label": "unknown", "knowledge_pitch_version_id": None, "retell_agent_version": ""}
    return {
        "prompt_version_label": f"v{version.version_number}",
        "knowledge_pitch_version_id": version.id,
        "retell_agent_version": version.retell_agent_version or "",
    }


def _remote_snapshot(gateway: Any, settings: Settings) -> dict[str, Any]:
    agent = as_mapping(gateway.retrieve_agent(settings.retell_agent_id))
    engine = agent.get("response_engine") or {}
    if not isinstance(engine, dict):
        engine = as_mapping(engine)
    llm_id = str(engine.get("llm_id") or "")
    if not llm_id:
        raise RuntimeError("Retell agent has no retell-llm response engine.")
    llm = as_mapping(gateway.retrieve_llm(llm_id))
    return {
        "agent": agent,
        "llm_id": llm_id,
        "llm": llm,
        "general_prompt": str(llm.get("general_prompt") or ""),
        "begin_message": str(llm.get("begin_message") or ""),
        "modified_at": str(llm.get("last_modification_timestamp") or ""),
        "tools": llm.get("general_tools"),
        "version": llm.get("version"),
    }


def publish_to_retell(
    session: Session,
    settings: Settings,
    gateway: Any,
    user: UserAccount | None,
    *,
    force: bool = False,
) -> dict[str, Any]:
    """Update Retell LLM prompt/begin_message only, then publish agent version and verify.

    Does not place calls or send SMS. Preserves tools/routing/voice/model by omitting them
    from the LLM update payload.
    """
    ws = get_or_create_workspace(session)
    if not settings.retell_api_key or not settings.retell_agent_id:
        raise ValueError("Retell is not configured.")
    if ws.publish_status == "publishing":
        raise ValueError("Publish already in progress.")

    from scalify_calling.services.prompt_composer import compose_prompt_for_session

    content = content_from_json(ws.draft_content_json)
    composed = compose_prompt_for_session(session, content)
    actor = _actor(user)
    ws.publish_status = "publishing"
    ws.publish_error = ""
    ws.conflict_detected = False
    ws.conflict_detail = ""
    ws.updated_at = utcnow()
    session.commit()

    try:
        remote = _remote_snapshot(gateway, settings)
        expected_prompt_fp = ws.remote_prompt_fingerprint
        expected_begin_fp = ws.remote_begin_fingerprint
        expected_mod = ws.remote_llm_modified_at
        if expected_prompt_fp or expected_begin_fp or expected_mod:
            current_prompt_fp = content_fingerprint(remote["general_prompt"])
            current_begin_fp = content_fingerprint(remote["begin_message"])
            conflict = False
            detail = ""
            if expected_prompt_fp and current_prompt_fp != expected_prompt_fp:
                conflict = True
                detail = "Retell general_prompt differs from the last verified publish."
            elif expected_begin_fp and current_begin_fp != expected_begin_fp:
                conflict = True
                detail = "Retell begin_message differs from the last verified publish."
            elif expected_mod and remote["modified_at"] and remote["modified_at"] != expected_mod:
                conflict = True
                detail = "Retell LLM was modified outside Scalify since the last verified publish."
            if conflict and not force:
                ws = session.get(KnowledgePitchWorkspace, 1)
                assert ws is not None
                ws.publish_status = "failed"
                ws.publish_error = "Remote conflict detected; publish aborted."
                ws.conflict_detected = True
                ws.conflict_detail = detail
                ws.updated_at = utcnow()
                session.commit()
                return {
                    "ok": False,
                    "publish_status": "failed",
                    "conflict_detected": True,
                    "conflict_detail": detail,
                    "error": ws.publish_error,
                }

        # Retell rejects LLM updates while the current agent version is published.
        # Create an unpublished draft version first, patch prompt fields only, then publish.
        agent_version = ""
        if hasattr(gateway, "create_draft_agent_version"):
            agent_version = str(gateway.create_draft_agent_version(settings.retell_agent_id) or "")

        gateway.update_llm(
            remote["llm_id"],
            general_prompt=composed["general_prompt"],
            begin_message=composed["begin_message"],
        )
        if hasattr(gateway, "create_and_publish_agent_version"):
            agent_version = str(
                gateway.create_and_publish_agent_version(settings.retell_agent_id) or agent_version
            )
        elif hasattr(gateway, "publish_agent"):
            agent_version = str(gateway.publish_agent(settings.retell_agent_id) or agent_version)

        verified_remote = _remote_snapshot(gateway, settings)
        prompt_ok = verified_remote["general_prompt"] == composed["general_prompt"]
        begin_ok = verified_remote["begin_message"] == composed["begin_message"]
        # Tools must still be present if they were before.
        tools_before = remote.get("tools")
        tools_after = verified_remote.get("tools")
        tools_ok = True
        if tools_before is not None:
            tools_ok = json.dumps(tools_before, sort_keys=True, default=str) == json.dumps(
                tools_after, sort_keys=True, default=str
            )

        ws = session.get(KnowledgePitchWorkspace, 1)
        assert ws is not None
        if not (prompt_ok and begin_ok and tools_ok):
            ws.publish_status = "failed"
            ws.publish_error = "Remote verification failed; existing Retell settings were not marked published."
            if not tools_ok:
                ws.publish_error = "Publish verification failed: general_tools changed unexpectedly."
            ws.updated_at = utcnow()
            session.commit()
            return {
                "ok": False,
                "publish_status": "failed",
                "conflict_detected": False,
                "error": ws.publish_error,
            }

        next_num = int(session.scalar(select(func.max(KnowledgePitchVersion.version_number))) or 0) + 1
        version = KnowledgePitchVersion(
            version_number=next_num,
            content_json=content_to_json(content),
            generated_prompt=composed["general_prompt"],
            begin_message=composed["begin_message"],
            kind="published",
            remote_verified=True,
            retell_llm_id=verified_remote["llm_id"],
            retell_agent_version=str(agent_version or object_value(verified_remote["agent"], "version") or ""),
            note="Published and verified via Scalify",
            created_by=actor,
            published_by=actor,
            created_at=utcnow(),
            published_at=utcnow(),
        )
        session.add(version)
        session.flush()
        ws.published_version_id = version.id
        ws.publish_status = "published"
        ws.publish_error = ""
        ws.conflict_detected = False
        ws.conflict_detail = ""
        ws.remote_prompt_fingerprint = content_fingerprint(verified_remote["general_prompt"])
        ws.remote_begin_fingerprint = content_fingerprint(verified_remote["begin_message"])
        ws.remote_llm_modified_at = str(verified_remote["modified_at"] or "")
        ws.retell_llm_id = verified_remote["llm_id"]
        ws.retell_agent_version = version.retell_agent_version
        ws.published_at = utcnow()
        ws.published_by = actor
        ws.updated_at = utcnow()
        session.commit()
        return {
            "ok": True,
            "publish_status": "published",
            "version_id": version.id,
            "version_number": version.version_number,
            "retell_agent_version": version.retell_agent_version,
            "remote_verified": True,
        }
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        ws = session.get(KnowledgePitchWorkspace, 1)
        if ws is not None:
            ws.publish_status = "failed"
            # Never leak raw provider secrets into API responses.
            message = str(exc)
            if settings.retell_api_key and settings.retell_api_key in message:
                message = message.replace(settings.retell_api_key, "[redacted]")
            ws.publish_error = (message or "Publish failed")[:500]
            ws.updated_at = utcnow()
            session.commit()
            return {
                "ok": False,
                "publish_status": "failed",
                "conflict_detected": ws.conflict_detected,
                "conflict_detail": ws.conflict_detail,
                "error": ws.publish_error,
            }
        raise
