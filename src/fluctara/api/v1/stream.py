# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Stream
"""Prepare and activate account-bound audio streams.

``POST /tokens`` prepares render parameters without consuming an allowance.
``POST /activate`` reserves the authenticated account's start and returns the
playable URL. ``GET /audio`` serves WAV bytes with Range support; the client
confirms actual playback through the listening ``started`` endpoint. Fetching,
seeking and retries do not create new admissions. Old tokens without an owner
and admission are refused, so backend and frontend must be deployed together.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from functools import partial
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.listening import get_listening_store, resolve_listening_policy
from fluctara.billing.admitted_file import AdmittedFileResponse
from fluctara.billing.listening_store import ListeningDenied
from fluctara.platform.membership import Tier
from fluctara.platform.stream_tokens import (
    INVALID_STREAM_TOKEN_MESSAGE,
    RETIRED_STREAM_TOKEN_MESSAGE,
    RetiredStreamToken,
    create_stream_token,
    verify_stream_token,
)
from fluctara.protocols.stream_cache import StreamCacheFull, prune_cache, render_to_cache
from fluctara.protocols.templates import PROTOCOL_TEMPLATES, protocol_template_wav_bytes
from fluctara.refusals import refusal_detail

router = APIRouter(prefix="/api/v1/stream", tags=["stream"])


class StreamTokenRequest(BaseModel):
    """Render parameters of a stream to prepare."""

    model_config = ConfigDict(allow_inf_nan=False)
    protocol_id: str
    duration_s: float | None = Field(default=None, gt=0)
    sample_rate: int = Field(44100, ge=8000, le=192000)
    bit_depth: Literal[16, 24, 32] = 16
    amplitude_scale: float = Field(1.0, ge=0.0, le=1.0)


class StreamTokenResponse(BaseModel):
    """A signed stream token and the URL that serves it."""

    token: str
    url: str
    expires_in: int
    content_type: str = "audio/wav"
    admission_id: str | None = None


class StreamActivationRequest(BaseModel):
    """One authenticated start intent for a prepared, owner-bound stream."""

    model_config = ConfigDict(extra="forbid")
    token: str = Field(min_length=1, max_length=4096)
    intent_id: str = Field(min_length=1, max_length=128)


def _verified_claims(token: str, secret: str) -> dict[str, Any] | None:
    """Verify a stream token, refusing the retired raw-secret derivation."""
    try:
        return verify_stream_token(token, secret)
    except RetiredStreamToken as exc:
        raise HTTPException(status_code=401, detail=RETIRED_STREAM_TOKEN_MESSAGE) from exc


def _source_key(claims: dict[str, Any]) -> str:
    """Return the listening source key of a token's render parameters."""
    render = {
        key: claims[key]
        for key in (
            "protocol_id",
            "duration_s",
            "sample_rate",
            "bit_depth",
            "amplitude_scale",
        )
    }
    return "stream:" + hashlib.sha256(json.dumps(render, sort_keys=True).encode()).hexdigest()


@router.post("/tokens", response_model=StreamTokenResponse)
def issue_stream_token(req: StreamTokenRequest, request: Request) -> StreamTokenResponse:
    """Prepare an owner-bound render; no listening slot or playable URL yet."""
    if req.protocol_id not in PROTOCOL_TEMPLATES:
        raise HTTPException(404, "Protocol template not found")
    duration_s = req.duration_s or PROTOCOL_TEMPLATES[req.protocol_id].total_duration_minutes * 60
    try:
        protocol_template_wav_bytes(
            req.protocol_id,
            duration_s=duration_s,
            sample_rate=req.sample_rate,
            bit_depth=req.bit_depth,
        )
    except ValueError as exc:
        raise HTTPException(422, refusal_detail(exc, "Invalid protocol render parameters")) from exc
    secret: str = request.app.state.stream_secret
    ttl: int = request.app.state.stream_token_ttl
    token = create_stream_token(
        secret,
        protocol_id=req.protocol_id,
        duration_s=duration_s,
        sample_rate=req.sample_rate,
        bit_depth=req.bit_depth,
        amplitude_scale=req.amplitude_scale,
        ttl_s=ttl,
        user_id=get_current_user_id(request),
    )
    return StreamTokenResponse(
        token=token,
        url=f"/api/v1/stream/audio?token={token}",
        expires_in=ttl,
    )


@router.post("/activate", response_model=StreamTokenResponse)
def activate_stream(body: StreamActivationRequest, request: Request) -> StreamTokenResponse:
    """Admit a prepared stream once and return a playable duration-bound token."""
    user_id = get_current_user_id(request)
    secret: str = request.app.state.stream_secret
    claims = _verified_claims(body.token, secret)
    if claims is None or claims.get("user_id") != user_id:
        raise HTTPException(403, "Prepared stream does not belong to this account or has expired")
    policy = resolve_listening_policy(request, user_id)
    try:
        admission = get_listening_store(request).admit(
            user_id,
            body.intent_id,
            _source_key(claims),
            claims["duration_s"],
            Tier[policy.tier],
            datetime.now(UTC),
        )
    except ListeningDenied as exc:
        raise HTTPException(409, str(exc)) from exc
    ttl: int = request.app.state.stream_token_ttl
    token = create_stream_token(
        secret,
        protocol_id=claims["protocol_id"],
        duration_s=claims["duration_s"],
        sample_rate=claims["sample_rate"],
        bit_depth=claims["bit_depth"],
        amplitude_scale=claims["amplitude_scale"],
        ttl_s=ttl,
        user_id=user_id,
        admission_id=admission.admission_id,
    )
    return StreamTokenResponse(
        token=token,
        url=f"/api/v1/stream/audio?token={token}",
        expires_in=ttl,
        admission_id=admission.admission_id,
    )


@router.get("/audio")
def stream_audio(token: str, request: Request) -> AdmittedFileResponse:
    """Serve an admitted stream's WAV from the render cache with Range support.

    The admission records what is served. From half of the file on, cancelling the preparation
    gives no place back; a preparation that was cancelled before is not served further.
    """
    secret: str = request.app.state.stream_secret
    claims = _verified_claims(token, secret)
    if claims is None:
        raise HTTPException(401, INVALID_STREAM_TOKEN_MESSAGE)
    store = get_listening_store(request)
    admission = store.get(claims.get("admission_id", ""), claims.get("user_id", ""))
    if (
        admission is None
        or admission.status == "cancelled"
        or admission.source_key != _source_key(claims)
    ):
        raise HTTPException(403, "Start the session online before requesting audio")
    try:
        path = render_to_cache(
            claims["protocol_id"],
            duration_s=claims["duration_s"],
            sample_rate=claims["sample_rate"],
            bit_depth=claims["bit_depth"],
            amplitude_scale=claims["amplitude_scale"],
        )
    except KeyError as exc:
        raise HTTPException(404, "Protocol template not found") from exc
    except StreamCacheFull as exc:
        raise HTTPException(
            503, "Too many streams are being prepared; try again in a minute", {"Retry-After": "60"}
        ) from exc
    current = store.get(admission.admission_id, admission.user_id)
    if current is None or current.status == "cancelled":
        raise HTTPException(403, "Listening preparation was cancelled")
    prune_cache(request.app.state.stream_token_ttl * 2)
    # No filename → no Content-Disposition: attachment, so the <audio> element
    # streams inline rather than triggering a download.
    return AdmittedFileResponse(
        path,
        serve=partial(store.serve, admission.admission_id, admission.user_id),
        media_type="audio/wav",
    )
