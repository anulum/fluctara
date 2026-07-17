# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Stream
"""Signed-URL audio streaming.

``POST /api/v1/stream/tokens`` (Bearer) issues a short-lived signed token for a
specific protocol render. ``GET /api/v1/stream/audio?token=...`` is exempt from
Bearer auth — it validates the query-param token instead — and serves the
rendered WAV with Range support, so an HTML5 ``<audio>`` element can stream and
seek a full-length session.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from fluctara.platform.stream_tokens import create_stream_token, verify_stream_token
from fluctara.protocols.stream_cache import prune_cache, render_to_cache
from fluctara.protocols.templates import PROTOCOL_TEMPLATES

router = APIRouter(prefix="/api/v1/stream", tags=["stream"])


class StreamTokenRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    protocol_id: str
    duration_s: float | None = Field(default=None, gt=0)
    sample_rate: int = Field(44100, ge=8000, le=192000)
    bit_depth: Literal[16, 24, 32] = 16
    amplitude_scale: float = Field(1.0, ge=0.0, le=1.0)


class StreamTokenResponse(BaseModel):
    token: str
    url: str
    expires_in: int
    content_type: str = "audio/wav"


@router.post("/tokens", response_model=StreamTokenResponse)
def issue_stream_token(req: StreamTokenRequest, request: Request) -> StreamTokenResponse:
    if req.protocol_id not in PROTOCOL_TEMPLATES:
        raise HTTPException(404, "Protocol template not found")
    secret: str = request.app.state.stream_secret
    ttl: int = request.app.state.stream_token_ttl
    token = create_stream_token(
        secret,
        protocol_id=req.protocol_id,
        duration_s=req.duration_s,
        sample_rate=req.sample_rate,
        bit_depth=req.bit_depth,
        amplitude_scale=req.amplitude_scale,
        ttl_s=ttl,
    )
    return StreamTokenResponse(
        token=token,
        url=f"/api/v1/stream/audio?token={token}",
        expires_in=ttl,
    )


@router.get("/audio")
def stream_audio(token: str, request: Request) -> FileResponse:
    secret: str = request.app.state.stream_secret
    claims = verify_stream_token(token, secret)
    if claims is None:
        raise HTTPException(401, "Invalid or expired stream token")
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
    prune_cache(request.app.state.stream_token_ttl * 2)
    # No filename → no Content-Disposition: attachment, so the <audio> element
    # streams inline rather than triggering a download.
    return FileResponse(str(path), media_type="audio/wav")
