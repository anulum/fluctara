# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cymatics
"""Bounded text-JSON cymatics streaming with recoverable fixed input refusals."""

from __future__ import annotations

import json
import logging
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from fluctara.cymatics.contracts import (
    ChladniRequest,
    FaradayRequest,
    LissajousRequest,
    OscilloscopeRequest,
    ResolutionRequest,
    SpectrumRequest,
)
from fluctara.cymatics.generator import CymaticsGenerator
from fluctara.platform.auth import ACCESS_COOKIE, get_auth_secret, verify_token
from fluctara.ws.auth import authenticate_paid_ws

router = APIRouter()
_logger = logging.getLogger(__name__)
_MAX_MESSAGE_BYTES = 8 * 1024 * 1024
_INVALID_INPUT = {"type": "error", "msg": "Invalid cymatics request"}
_UNKNOWN_ACTION = {"type": "error", "msg": "Unknown cymatics action"}
_ACTIONS = frozenset({"configure", "chladni", "faraday", "lissajous", "oscilloscope", "spectrum"})


def _generate(
    action: str, payload: dict[str, Any], engine: CymaticsGenerator, resolution: int
) -> dict[str, Any]:
    """Validate the requested study and supply missing grid or trace defaults in the payload."""
    if action == "chladni":
        payload.setdefault("resolution", resolution)
        req = ChladniRequest.model_validate(payload)
        return CymaticsGenerator(req.resolution).chladni(req.m, req.n, req.frequency)
    if action == "faraday":
        payload.setdefault("resolution", resolution)
        faraday = FaradayRequest.model_validate(payload)
        return CymaticsGenerator(faraday.resolution).faraday(
            faraday.frequency, faraday.amplitude, faraday.viscosity
        )
    if action == "lissajous":
        curve = LissajousRequest.model_validate(payload)
        return engine.lissajous(curve.freq_x, curve.freq_y, curve.phase, curve.n_points)
    if action == "oscilloscope":
        payload.setdefault("frequencies", [10.0])
        trace = OscilloscopeRequest.model_validate(payload)
        return engine.oscilloscope(
            trace.frequencies, trace.amplitudes, trace.duration_ms, trace.sample_rate
        )
    spectrum = SpectrumRequest.model_validate(payload)
    return engine.spectrum(
        signal=spectrum.signal, frequencies=spectrum.frequencies, sample_rate=spectrum.sample_rate
    )


@router.websocket("/ws/cymatics")
async def cymatics_stream(ws: WebSocket) -> None:
    """Serve connection-local studies; input refusals preserve the last valid grid.

    Accept text JSON objects up to 8 MiB. Authentication uses the shared cookie
    or query-token verifier. The shared frame guard closes expired access
    with 4401 before delivering input. The local expiry checks can close
    with 1008 before starting work or returning a completed study.
    CPU work runs off the event loop. Unsupported actions and malformed payloads
    return fixed errors without reflecting user content; unexpected faults are
    logged and return a fixed generation-failure message.
    """
    user_id = await authenticate_paid_ws(ws)
    if user_id is None:
        return
    token = ws.cookies.get(ACCESS_COOKIE) or ws.query_params.get("token", "").strip()
    resolution = 128
    engine = CymaticsGenerator(resolution)
    try:
        while True:
            message = await ws.receive()
            if message["type"] == "websocket.disconnect":
                return
            if verify_token(token, get_auth_secret(), expected_type="access") is None:
                await ws.close(code=1008)
                return
            text = message.get("text")
            if text is None or len(text.encode("utf-8")) > _MAX_MESSAGE_BYTES:
                await ws.send_json(_INVALID_INPUT)
                continue
            try:
                value = json.loads(text)
            except ValueError, RecursionError:
                await ws.send_json(_INVALID_INPUT)
                continue
            if not isinstance(value, dict):
                await ws.send_json(_INVALID_INPUT)
                continue
            action = value.pop("action", None)
            if not isinstance(action, str) or action not in _ACTIONS:
                await ws.send_json(_UNKNOWN_ACTION)
                continue
            try:
                if action == "configure":
                    req = ResolutionRequest.model_validate(value)
                    replacement = CymaticsGenerator(req.resolution)
                    engine = replacement
                    resolution = req.resolution
                    result: dict[str, Any] = {"type": "configured", "resolution": req.resolution}
                else:
                    result = await run_in_threadpool(_generate, action, value, engine, resolution)
            except ValidationError:
                await ws.send_json(_INVALID_INPUT)
                continue
            except Exception:
                _logger.exception("Cymatics generation failed")
                await ws.send_json({"type": "error", "msg": "Cymatics generation failed"})
                continue
            if verify_token(token, get_auth_secret(), expected_type="access") is None:
                await ws.close(code=1008)
                return
            await ws.send_json(result)
    except WebSocketDisconnect:
        return
