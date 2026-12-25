"""Knowledge & Pitch + Call Review dashboard APIs."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from scalify_calling.config import Settings
from scalify_calling.deps import get_db, get_settings, require_api_access
from scalify_calling.models import UserAccount
from scalify_calling.services import call_review_service, knowledge_pitch_service

router = APIRouter(prefix="/api/v1")


def _gateway(request: Request):
    return request.app.state.gateway


class KnowledgeDraftIn(BaseModel):
    content: dict = Field(default_factory=dict)


class PublishIn(BaseModel):
    force: bool = False
    confirm: bool = False


class ReviewStatusIn(BaseModel):
    review_status: str
    notes: str | None = None


class SuggestionUpdateIn(BaseModel):
    status: str
    edited_replacement: str | None = None


@router.get("/knowledge-pitch")
def get_knowledge_pitch(
    session: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    _user: UserAccount | None = Depends(require_api_access),
):
    ws = knowledge_pitch_service.get_or_create_workspace(session)
    session.commit()
    return knowledge_pitch_service.workspace_public(session, settings, ws)


@router.put("/knowledge-pitch/draft")
def put_knowledge_draft(
    body: KnowledgeDraftIn,
    session: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    user: UserAccount | None = Depends(require_api_access),
):
    try:
        ws = knowledge_pitch_service.save_draft(session, body.content, user)
        session.commit()
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return knowledge_pitch_service.workspace_public(session, settings, ws)


@router.post("/knowledge-pitch/clear-draft")
def clear_knowledge_draft(
    session: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    user: UserAccount | None = Depends(require_api_access),
):
    try:
        ws = knowledge_pitch_service.clear_draft(session, user)
        session.commit()
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return knowledge_pitch_service.workspace_public(session, settings, ws)


@router.get("/knowledge-pitch/preview")
def preview_knowledge(
    session: Session = Depends(get_db),
    _user: UserAccount | None = Depends(require_api_access),
):
    knowledge_pitch_service.get_or_create_workspace(session)
    session.commit()
    return knowledge_pitch_service.preview(session)


@router.get("/knowledge-pitch/compare")
def compare_knowledge(
    session: Session = Depends(get_db),
    _user: UserAccount | None = Depends(require_api_access),
):
    knowledge_pitch_service.get_or_create_workspace(session)
    session.commit()
    return knowledge_pitch_service.compare(session)


@router.get("/knowledge-pitch/versions")
def list_knowledge_versions(
    session: Session = Depends(get_db),
    _user: UserAccount | None = Depends(require_api_access),
):
    return {"items": knowledge_pitch_service.list_versions(session)}


@router.post("/knowledge-pitch/versions/{version_id}/restore")
def restore_knowledge_version(
    version_id: int,
    session: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    user: UserAccount | None = Depends(require_api_access),
):
    try:
        ws = knowledge_pitch_service.restore_version_as_draft(session, version_id, user)
        session.commit()
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return knowledge_pitch_service.workspace_public(session, settings, ws)


@router.post("/knowledge-pitch/publish")
def publish_knowledge(
    body: PublishIn,
    request: Request,
    session: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    user: UserAccount | None = Depends(require_api_access),
):
    if not body.confirm:
        raise HTTPException(status_code=400, detail="Set confirm=true to publish to Retell.")
    try:
        result = knowledge_pitch_service.publish_to_retell(
            session,
            settings,
            _gateway(request),
            user,
            force=body.force,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return result


@router.get("/call-review")
def list_call_review(
    date_from: str | None = None,
    date_to: str | None = None,
    outcome: str = "",
    service: str = "",
    review_status: str = "",
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
    session: Session = Depends(get_db),
    _user: UserAccount | None = Depends(require_api_access),
):
    def _parse(value: str | None) -> datetime | None:
        if not value:
            return None
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"Invalid date: {value}") from exc

    return call_review_service.list_review_calls(
        session,
        date_from=_parse(date_from),
        date_to=_parse(date_to),
        outcome=outcome,
        service=service,
        review_status=review_status,
        page=page,
        page_size=page_size,
    )


@router.get("/call-review/{attempt_id}")
def get_call_review(
    attempt_id: int,
    session: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    _user: UserAccount | None = Depends(require_api_access),
):
    detail = call_review_service.call_review_detail(session, attempt_id, settings)
    if detail is None:
        raise HTTPException(status_code=404, detail="Call not found.")
    session.commit()
    return detail


@router.patch("/call-review/{attempt_id}")
def patch_call_review(
    attempt_id: int,
    body: ReviewStatusIn,
    session: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    user: UserAccount | None = Depends(require_api_access),
):
    try:
        call_review_service.update_review_status(
            session, attempt_id, body.review_status, user, notes=body.notes
        )
        session.commit()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    detail = call_review_service.call_review_detail(session, attempt_id, settings)
    return detail


@router.post("/call-review/{attempt_id}/analyze")
def analyze_call(
    attempt_id: int,
    session: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    user: UserAccount | None = Depends(require_api_access),
):
    try:
        result = call_review_service.enqueue_analysis(session, settings, attempt_id, user)
        session.commit()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return result


@router.patch("/call-review/suggestions/{suggestion_id}")
def patch_suggestion(
    suggestion_id: int,
    body: SuggestionUpdateIn,
    session: Session = Depends(get_db),
    user: UserAccount | None = Depends(require_api_access),
):
    try:
        row = call_review_service.set_suggestion_status(
            session,
            suggestion_id,
            body.status,
            user,
            edited_replacement=body.edited_replacement,
        )
        session.commit()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return call_review_service._suggestion_dict(row)


@router.post("/call-review/suggestions/{suggestion_id}/apply")
def apply_suggestion(
    suggestion_id: int,
    session: Session = Depends(get_db),
    user: UserAccount | None = Depends(require_api_access),
):
    try:
        result = call_review_service.apply_suggestion_to_draft(session, suggestion_id, user)
        session.commit()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return result
