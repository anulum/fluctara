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

from dataclasses import asdict

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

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

    try:
        while True:
            msg = await ws.receive_json()
            action = msg.get("action")

            if action == "sync":
                freq = msg.get("audio_freq", 10.0)
                coherence = msg.get("coherence", 0.0)
                result = engine.sync_with_entrainment(freq, coherence)
                await ws.send_json({"type": "sync", **result})

            elif action == "geometry":
                pattern = msg.get("pattern")
                result = engine.calculate_geometry(pattern)
                await ws.send_json({"type": "geometry", **result})

            elif action == "configure":
                mode = msg.get("mode")
                pattern = msg.get("pattern")
                engine.configure(mode, pattern)
                await ws.send_json({"type": "configured", **asdict(engine.state)})

            elif action == "state":
                await ws.send_json({"type": "state", **asdict(engine.state)})

            else:
                await ws.send_json({"type": "error", "msg": f"unknown action: {action}"})

    except WebSocketDisconnect:
        pass
