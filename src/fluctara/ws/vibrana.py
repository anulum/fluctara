# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Vibrana WebSocket
"""VIBRANA entrainment WebSocket — real-time geometry and sync updates.

The `/ws/vibrana` path is a frozen external contract (VIBRANA = public
brand); the implementation is the content-named
`fluctara.sacredgeometry.SacredGeometryVisualizer` (P2 rename 2026-07-13). The socket
drives the authenticated account's own visualizer
(:func:`fluctara.sacredgeometry.accounts.visualizer_for`), the same one its REST calls use.
"""

from __future__ import annotations

import json
from dataclasses import asdict

from fastapi import APIRouter, WebSocket

from fluctara.api.v1.vibrana import ConfigureRequest, SyncRequest
from fluctara.sacredgeometry.accounts import visualizer_for
from fluctara.ws.auth import authenticate_ws

router = APIRouter()


@router.websocket("/ws/vibrana")
async def vibrana_stream(ws: WebSocket) -> None:
    """Answer sync, geometry, configure and state messages for the account's visualizer."""
    user_id = await authenticate_ws(ws)
    if user_id is None:
        return

    engine = visualizer_for(user_id)

    while True:
        frame = await ws.receive()
        if frame["type"] == "websocket.disconnect":
            return
        try:
            msg = json.loads(frame.get("text") or "")
            if not isinstance(msg, dict):
                raise ValueError("Expected a message object")
            action = msg.get("action")
            if action == "sync":
                sync = SyncRequest.model_validate(msg)
                result = engine.sync_with_entrainment(sync.audio_freq, sync.coherence)
                reply = {"type": "sync", **result}
            elif action == "geometry":
                pattern = ConfigureRequest.model_validate(msg).pattern
                reply = {"type": "geometry", **engine.calculate_geometry(pattern)}
            elif action == "configure":
                config = ConfigureRequest.model_validate(msg)
                state = engine.configure(config.mode, config.pattern)
                reply = {"type": "configured", **asdict(state)}
            elif action == "state":
                reply = {"type": "state", **asdict(engine.state)}
            else:
                reply = {"type": "error", "msg": f"unknown action: {action}"}
        except (ValueError, OverflowError, RecursionError):
            reply = {"type": "error", "msg": "Invalid VIBRANA message"}
        await ws.send_json(reply)
