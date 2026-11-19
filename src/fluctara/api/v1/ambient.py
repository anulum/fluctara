# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Authenticated ambient PCM transport
"""Private, non-cacheable two-second mono chunks; never full-track exports."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.functional_audio import router as functional_router
from fluctara.audio.ambient_admission import AmbientAdmission
from fluctara.audio.ambient_chunks import AmbientChunkError
from fluctara.contracts.ambient_playback import AMBIENT_CHUNK_PATH, AmbientChunkRequestVersion

router = APIRouter(tags=["audio"])
router.include_router(functional_router)
_admission = AmbientAdmission()


def ambient_admission() -> AmbientAdmission:
    """Return the process-wide shared admission ledger."""
    return _admission


@router.post(
    AMBIENT_CHUNK_PATH,
    response_class=Response,
    responses={
        200: {
            "content": {
                "application/octet-stream": {
                    "schema": {
                        "type": "string",
                        "format": "binary",
                    }
                }
            }
        }
    },
)
async def ambient_chunk(
    body: AmbientChunkRequestVersion,
    request: Request,
    principal: Annotated[str, Depends(get_current_user_id)],
    admission: Annotated[AmbientAdmission, Depends(ambient_admission)],
) -> Response:
    """Deliver a source interval, echoing request/epoch/revision in its binary header.

    Errors use a stable code and request_id; 429 includes Retry-After. Capacity
    is process-local and remains reserved while a disconnected render finishes.

    Both request versions are served from one path. The version is the
    discriminator, so a request declaring neither is refused as unprocessable
    rather than read as the older one — a client sending a carrier this server
    does not understand gets no audio, instead of audio whose bed level nothing
    checked.
    """
    headers = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
    try:
        if await request.is_disconnected():
            raise AmbientChunkError(499, "ambient_client_disconnected")
        payload = await admission.render(principal, body)
    except AmbientChunkError as exc:
        if exc.status == 429:
            headers["Retry-After"] = "1" if exc.code == "ambient_busy" else "60"
        return JSONResponse(
            {"detail": {"code": exc.code, "request_id": body.request_id}},
            status_code=exc.status,
            headers=headers,
        )
    return Response(payload, media_type="application/octet-stream", headers=headers)
