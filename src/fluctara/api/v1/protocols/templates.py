# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Protocol template routes
"""Guided protocol templates: the catalogue, its search, store-backed sessions and audio renders."""

from __future__ import annotations

from typing import Annotated, Any, Literal, Protocol

from fastapi import Depends, HTTPException, Query
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)

from fluctara.api.v1.audio_accounting import AudioResourceRoute
from fluctara.api.v1.audio_render_queue import RenderedStreamResponse, estimated_output_bytes
from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.protocols.routing import family_router
from fluctara.db.deps import Session, get_db

router = family_router()


class _TemplateSessions(Protocol):
    """Store-backed guided template-session operations used by the routes."""

    def start(self, protocol_id: str, user_id: str) -> dict[str, Any]:
        """Start and persist a template session for ``user_id``."""
        ...

    def get(self, session_id: str, owner: str) -> dict[str, Any]:
        """Return ``owner``'s template session."""
        ...

    def advance(self, session_id: str, owner: str) -> dict[str, Any]:
        """Advance ``owner``'s template session to its next phase."""
        ...

    def stop(self, session_id: str, owner: str) -> dict[str, Any]:
        """Stop ``owner``'s template session."""
        ...


def _template_sessions(db: Session = Depends(get_db)) -> _TemplateSessions:
    """Store-backed template-session lifecycle for this request (persistence
    import deferred so importing the route does not pull in the DB layer)."""
    from fluctara.protocols.template_persistence import PersistedTemplateSessions

    return PersistedTemplateSessions(db)


class TemplateAudioBody(BaseModel):
    """Render options of a protocol template; the template itself is named in the path."""

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")
    duration_s: float | None = Field(
        default=None, gt=0, le=3600, description="Seconds; omitted, the template's own length."
    )
    sample_rate: int = Field(44100, ge=8000, le=192000)
    bit_depth: Literal[16, 24, 32] = 16
    amplitude_scale: float = Field(1.0, ge=0.0, le=1.0)


class TemplateAudioRequest(TemplateAudioBody):
    """A template render as queued: the path's template id with its render options."""

    protocol_id: str

    @model_validator(mode="after")
    def _renderable(self) -> TemplateAudioRequest:
        """Refuse a render with an empty phase or beyond the 4 GiB WAV size limit."""
        from fluctara.protocols.templates import protocol_template_wav_bytes

        try:
            protocol_template_wav_bytes(
                self.protocol_id,
                duration_s=self.duration_s,
                sample_rate=self.sample_rate,
                bit_depth=self.bit_depth,
            )
        except KeyError:
            # An unknown id is answered with 404 before validation reaches here.
            raise ValueError("unknown protocol template") from None
        return self


def _template_with_digest(protocol: dict[str, Any]) -> dict[str, Any]:
    """Attach ``template_sha256`` to a protocol-template payload."""
    from fluctara.protocols.templates import protocol_template_sha256

    return {
        **protocol,
        "template_sha256": protocol_template_sha256(str(protocol["id"])),
    }


@router.get("/templates", summary="List templates")
def list_templates() -> Any:
    """List the available protocol templates."""
    from fluctara.protocols.templates import list_protocol_templates

    protocols = [_template_with_digest(item) for item in list_protocol_templates()]
    return {"protocols": protocols, "total": len(protocols)}


@router.get("/templates/categories", summary="List template categories")
def list_template_categories() -> Any:
    """List the protocol-template categories."""
    from fluctara.protocols.templates import list_protocol_categories

    return {"categories": list_protocol_categories()}


@router.get("/templates/popular", summary="List popular templates")
def list_popular_templates(limit: Annotated[int, Query(ge=1, le=50)] = 10) -> Any:
    """List the most-used protocol templates (1–50 results)."""
    from fluctara.protocols.templates import list_popular_protocol_templates

    protocols = [_template_with_digest(item) for item in list_popular_protocol_templates(limit)]
    return {"protocols": protocols, "total": len(protocols)}


@router.get("/templates/search", summary="Search templates")
def search_templates(q: Annotated[str, Query(min_length=1, max_length=128)]) -> Any:
    """Full-text search across protocol templates using a non-blank query."""
    from fluctara.protocols.templates import search_protocol_templates

    cleaned = q.strip()
    if not cleaned:
        raise HTTPException(422, "Search query must not be blank")
    results = [_template_with_digest(item) for item in search_protocol_templates(cleaned)]
    return {"query": cleaned, "results": results, "total": len(results)}


@router.get("/templates/category/{category}", summary="List templates in a category")
def list_templates_by_category(category: str) -> Any:
    """List protocol templates within one category."""
    from fluctara.protocols.templates import (
        list_protocol_categories,
        list_protocol_templates_by_category,
    )

    protocols = [
        _template_with_digest(item) for item in list_protocol_templates_by_category(category)
    ]
    known_categories = {item["id"] for item in list_protocol_categories()}
    if category not in known_categories:
        raise HTTPException(404, "Protocol template category not found")
    return {"category": category, "protocols": protocols, "total": len(protocols)}


@router.get("/templates/{protocol_id}", summary="Get a template")
def get_template(protocol_id: str) -> Any:
    """Fetch one protocol template by id."""
    from fluctara.protocols.templates import get_protocol_template

    protocol = get_protocol_template(protocol_id)
    if protocol is None:
        raise HTTPException(404, "Protocol template not found")
    return _template_with_digest(protocol)


@router.post("/templates/{protocol_id}/session/start", summary="Start a template session")
def start_template_session(
    protocol_id: str,
    user_id: str = Depends(get_current_user_id),
    sessions: _TemplateSessions = Depends(_template_sessions),
) -> Any:
    """Begin a guided session from a protocol template."""
    try:
        return sessions.start(protocol_id, user_id)
    except KeyError as exc:
        raise HTTPException(404, "Protocol template not found") from exc


@router.post("/session/start/{protocol_id}", summary="Start a session by protocol id")
def start_template_session_standalone_shape(
    protocol_id: str,
    user_id: str = Depends(get_current_user_id),
    sessions: _TemplateSessions = Depends(_template_sessions),
) -> Any:
    """Begin a session directly from a protocol id."""
    try:
        return sessions.start(protocol_id, user_id)
    except KeyError as exc:
        raise HTTPException(404, "Protocol template not found") from exc


@router.get("/templates/session/{session_id}", summary="Get a session")
@router.get("/session/{session_id}", summary="Get a session")
def get_template_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
    sessions: _TemplateSessions = Depends(_template_sessions),
) -> Any:
    """Return the state of a running protocol session (the caller's own)."""
    try:
        return sessions.get(session_id, owner=user_id)
    except KeyError as exc:
        raise HTTPException(404, "Protocol template session not found") from exc


@router.post("/templates/session/{session_id}/next", summary="Advance a session")
@router.post("/session/{session_id}/next", summary="Advance a session")
def advance_template_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
    sessions: _TemplateSessions = Depends(_template_sessions),
) -> Any:
    """Move the caller's own protocol session to its next phase."""
    try:
        return sessions.advance(session_id, owner=user_id)
    except KeyError as exc:
        raise HTTPException(404, "Protocol template session not found") from exc


@router.post("/templates/session/{session_id}/stop", summary="Stop a session")
@router.post("/session/{session_id}/stop", summary="Stop a session")
def stop_template_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
    sessions: _TemplateSessions = Depends(_template_sessions),
) -> Any:
    """Stop the caller's own running protocol session."""
    try:
        return sessions.stop(session_id, owner=user_id)
    except KeyError as exc:
        raise HTTPException(404, "Protocol template session not found") from exc


def _template_audio_request(protocol_id: str, body: TemplateAudioBody) -> TemplateAudioRequest:
    """Bind the path's template id to the render options, answering 404 for an unknown id."""
    from pydantic import ValidationError

    from fluctara.protocols.templates import PROTOCOL_TEMPLATES

    if protocol_id not in PROTOCOL_TEMPLATES:
        raise HTTPException(404, "Protocol template not found")
    try:
        return TemplateAudioRequest(protocol_id=protocol_id, **body.model_dump())
    except ValidationError as exc:
        raise HTTPException(422, exc.errors(include_url=False, include_context=False)) from exc


def _template_wav_bytes(req: TemplateAudioRequest) -> int:
    """Return the exact WAV size of a template render."""
    from fluctara.protocols.templates import protocol_template_wav_bytes

    return protocol_template_wav_bytes(
        req.protocol_id,
        duration_s=req.duration_s,
        sample_rate=req.sample_rate,
        bit_depth=req.bit_depth,
    )


@estimated_output_bytes(_template_wav_bytes)
def generate_template_audio(
    req: TemplateAudioRequest = Depends(_template_audio_request),
) -> RenderedStreamResponse:
    """Stream the phase-scheduled audio of a protocol template."""
    from fluctara.protocols.templates import protocol_template_stream

    stream = protocol_template_stream(
        req.protocol_id,
        duration_s=req.duration_s,
        sample_rate=req.sample_rate,
        bit_depth=req.bit_depth,
        amplitude_scale=req.amplitude_scale,
    )
    return RenderedStreamResponse(
        stream.iter_bytes(), media_type="audio/wav", content_length=stream.content_length
    )


router.add_api_route(
    "/templates/{protocol_id}/audio",
    generate_template_audio,
    methods=["POST"],
    summary="Generate template audio",
    route_class_override=AudioResourceRoute,
)
