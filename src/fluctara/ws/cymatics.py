# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cymatics
"""WebSocket endpoint for real-time cymatics pattern streaming."""

from __future__ import annotations

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from fluctara.cymatics.generator import CymaticsGenerator
from fluctara.ws.auth import authenticate_ws

router = APIRouter()


@router.websocket("/ws/cymatics")
async def cymatics_stream(ws: WebSocket) -> None:
    user_id = await authenticate_ws(ws)
    if user_id is None:
        return
    engine: CymaticsGenerator | None = None

    try:
        while True:
            msg = await ws.receive_json()
            action = msg.get("action")

            if action == "configure":
                resolution = msg.get("resolution", 128)
                engine = CymaticsGenerator(resolution=resolution)
                await ws.send_json({"type": "configured", "resolution": resolution})

            elif action == "chladni":
                if engine is None:
                    engine = CymaticsGenerator()
                m = msg.get("m", 3)
                n = msg.get("n", 5)
                frequency = msg.get("frequency", 440.0)
                pattern = engine.chladni(m=m, n=n, frequency=frequency)
                await ws.send_json({"type": "pattern", **pattern})

            elif action == "faraday":
                if engine is None:
                    engine = CymaticsGenerator()
                frequency = msg.get("frequency", 80.0)
                amplitude = msg.get("amplitude", 0.8)
                viscosity = msg.get("viscosity", 0.1)
                pattern = engine.faraday(
                    frequency=frequency,
                    amplitude=amplitude,
                    viscosity=viscosity,
                )
                await ws.send_json({"type": "pattern", **pattern})

            elif action == "lissajous":
                if engine is None:
                    engine = CymaticsGenerator()
                fx = msg.get("freq_x", 3.0)
                fy = msg.get("freq_y", 4.0)
                phase = msg.get("phase", 0.0)
                pattern = engine.lissajous(freq_x=fx, freq_y=fy, phase=phase)
                await ws.send_json({"type": "pattern", **pattern})

            elif action == "oscilloscope":
                if engine is None:
                    engine = CymaticsGenerator()
                frequencies = msg.get("frequencies", [10.0])
                amplitudes = msg.get("amplitudes")
                duration_ms = msg.get("duration_ms", 50.0)
                sr = msg.get("sample_rate", 44100)
                pattern = engine.oscilloscope(
                    frequencies=frequencies,
                    amplitudes=amplitudes,
                    duration_ms=duration_ms,
                    sample_rate=sr,
                )
                await ws.send_json({"type": "pattern", **pattern})

            elif action == "spectrum":
                if engine is None:
                    engine = CymaticsGenerator()
                frequencies = msg.get("frequencies")
                signal = msg.get("signal")
                sr = msg.get("sample_rate", 44100)
                pattern = engine.spectrum(
                    signal=signal,
                    frequencies=frequencies,
                    sample_rate=sr,
                )
                await ws.send_json({"type": "pattern", **pattern})

            else:
                await ws.send_json({"type": "error", "msg": f"unknown action: {action}"})

    except WebSocketDisconnect:
        pass
