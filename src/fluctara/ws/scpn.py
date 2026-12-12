# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Scpn
"""SCPN WebSocket endpoint — real-time UPDE and compiled Kuramoto-Sakaguchi-PRC streaming."""

from __future__ import annotations

import inspect
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict
from typing import Any, cast

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from fluctara.db.deps import Session, get_db
from fluctara.scpn.bridge import (
    DEFAULT_TOPOLOGY_BUDGET_MS,
    DEFAULT_TOPOLOGY_SUBSAMPLE_MAX,
    CompiledKuramotoBridge,
    SCPNBridge,
)
from fluctara.scpn.kuramoto_compiler import (
    CompiledKuramotoRefusalError,
    KuramotoProtocolCompiler,
    ObjectiveLiteral,
    resolve_account_calibration,
    resolve_seed_value,
)
from fluctara.ws.auth import authenticate_ws

router = APIRouter()


def _default_session_factory() -> Session:
    """Open a database session lazily so importing ``fluctara.ws.scpn`` stays light."""
    from fluctara.db.engine import get_session

    return get_session()


_session_factory: Callable[[], Session] = _default_session_factory


@contextmanager
def _ws_db_session(ws: WebSocket) -> Iterator[Session]:
    """Open a short-lived DB session honouring FastAPI ``dependency_overrides[get_db]``."""
    overrides = getattr(ws.app, "dependency_overrides", None)
    override = overrides.get(get_db) if isinstance(overrides, dict) else None
    if override is not None:
        produced = override()
        if inspect.isgenerator(produced):
            try:
                yield cast(Session, next(produced))
            finally:
                produced.close()
            return
        direct_session = cast(Session, produced)
        try:
            yield direct_session
        finally:
            direct_session.close()
        return
    session = _session_factory()
    try:
        yield session
    finally:
        session.close()


def _positive_integer(message: dict[str, object], name: str, default: int) -> int:
    """Read a positive integer from the message or use the supplied default."""
    value = message.get(name, default)
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be a positive integer")
    return value


def _optional_float(message: dict[str, object], name: str) -> float | None:
    """Convert an optional numeric field to float and reject invalid types or overflow."""
    value = message.get(name)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise CompiledKuramotoRefusalError(f"{name} must be a finite number")
    try:
        return float(value)
    except OverflowError as exc:
        raise CompiledKuramotoRefusalError(f"{name} must be a finite number") from exc


def _compile_from_ws_message(
    ws: WebSocket, user_id: str, msg: dict[str, object]
) -> CompiledKuramotoBridge:
    """Compile the requested program using calibration resolved for the authenticated user."""
    if "calibrated_from_measurement" in msg:
        raise CompiledKuramotoRefusalError(
            "calibrated_from_measurement is server-derived and not accepted from clients"
        )
    raw_obj = msg.get("objective", "phase_synchronisation")
    if raw_obj not in ("phase_synchronisation", "cluster_desynchronisation"):
        raise CompiledKuramotoRefusalError(
            "objective must be phase_synchronisation or cluster_desynchronisation"
        )
    objective: ObjectiveLiteral = raw_obj
    seed_explicit = "seed" in msg
    resolved_seed = resolve_seed_value(
        msg.get("seed", 42),
        msg.get("seed_decimal"),
        seed_explicit=seed_explicit,
    )
    with _ws_db_session(ws) as db:
        calibration = resolve_account_calibration(
            user_id,
            db=db,
            iaf_hz=_optional_float(msg, "iaf_hz"),
            smr_hz=_optional_float(msg, "smr_hz"),
            gamma_hz=_optional_float(msg, "gamma_hz"),
            respiratory_resonance_hz=_optional_float(msg, "respiratory_resonance_hz"),
            resting_heart_rate_hz=_optional_float(msg, "resting_heart_rate_hz"),
            left_ear_sl_gain=_optional_float(msg, "left_ear_sl_gain"),
            right_ear_sl_gain=_optional_float(msg, "right_ear_sl_gain"),
            cluster_focus_hz=_optional_float(msg, "cluster_focus_hz"),
        )
    dt_val = _optional_float(msg, "dt_s")
    struct_gain = _optional_float(msg, "structural_gain")
    noise_val = _optional_float(msg, "noise_sigma")
    drive_val = _optional_float(msg, "stimulus_drive")
    artifact = KuramotoProtocolCompiler.compile(
        objective=objective,
        dt_s=0.001 if dt_val is None else dt_val,
        seed=resolved_seed,
        structural_gain=1.2 if struct_gain is None else struct_gain,
        noise_sigma=0.20 if noise_val is None else noise_val,
        stimulus_drive=0.65 if drive_val is None else drive_val,
        calibration=calibration,
    )
    return CompiledKuramotoBridge(artifact)


def _parse_ws_observations(
    msg: dict[str, object],
) -> list[tuple[int, float, float, float, float]]:
    """Extract sensor positions and numeric readings from an observation frame."""
    raw_list = msg.get("observations")
    if not isinstance(raw_list, list):
        raise CompiledKuramotoRefusalError("observations must be a list of sensor entries")
    parsed: list[tuple[int, float, float, float, float]] = []
    for item in raw_list:
        if not isinstance(item, dict):
            raise CompiledKuramotoRefusalError("each observation entry must be an object")
        obs_idx = item.get("obs_idx")
        if isinstance(obs_idx, bool) or not isinstance(obs_idx, int) or obs_idx < 0:
            raise CompiledKuramotoRefusalError("obs_idx must be a non-negative integer")
        ph = _optional_float(item, "phase_rad")
        om = _optional_float(item, "omega_rad_s")
        qual = _optional_float(item, "quality")
        lat = _optional_float(item, "latency_s")
        if ph is None or om is None or qual is None or lat is None:
            raise CompiledKuramotoRefusalError(
                "observation requires phase_rad, omega_rad_s, quality, and latency_s"
            )
        parsed.append((obs_idx, ph, om, qual, lat))
    return parsed


def _snapshot_payload(bridge: SCPNBridge | CompiledKuramotoBridge, n_steps: int) -> dict[str, Any]:
    """Advance the active solver and serialize its snapshot for the socket."""
    if isinstance(bridge, CompiledKuramotoBridge):
        return bridge.step(n_steps)
    return asdict(bridge.step(n_steps))


@router.websocket("/ws/scpn")
async def scpn_stream(ws: WebSocket) -> None:
    """Authenticated WebSocket streaming UPDE or compiled Kuramoto-Sakaguchi-PRC dynamics."""
    user_id = await authenticate_ws(ws)
    if user_id is None:
        return
    bridge: SCPNBridge | CompiledKuramotoBridge | None = None

    try:
        while True:
            msg = await ws.receive_json()
            if not isinstance(msg, dict):
                await ws.send_json({"type": "error", "msg": "message must be a JSON object"})
                continue
            action = msg.get("action")

            if action == "init":
                try:
                    bridge = await run_in_threadpool(
                        SCPNBridge,
                        dt=msg.get("dt", 0.01),
                        field_pressure=msg.get("field_pressure", 0.1),
                        noise_amplitude=msg.get("noise_amplitude", 0.05),
                        initial_theta=msg.get("initial_theta"),
                    )
                except ValueError as exc:
                    await ws.send_json({"type": "error", "msg": str(exc)})
                    continue
                await ws.send_json({"type": "initialized"})

            elif action == "compile":
                from fluctara.db.field_seal import EncryptionKeyUnavailable, PHISealError
                from fluctara.personalization.calibration_passport import (
                    CalibrationPassportConflictError,
                )

                try:
                    bridge = await run_in_threadpool(_compile_from_ws_message, ws, user_id, msg)
                except CompiledKuramotoRefusalError as exc:
                    await ws.send_json({"type": "error", "msg": str(exc)})
                    continue
                except CalibrationPassportConflictError:
                    await ws.send_json(
                        {"type": "error", "msg": "Stored calibration passport cannot be verified"}
                    )
                    continue
                except (EncryptionKeyUnavailable, PHISealError):
                    await ws.send_json(
                        {
                            "type": "error",
                            "msg": "Personal calibration passport custody is unavailable",
                        }
                    )
                    continue
                except RuntimeError:
                    await ws.send_json(
                        {"type": "error", "msg": "Compiled SCPN engine is currently unavailable"}
                    )
                    continue
                snap = bridge.snapshot()
                prog = bridge.artifact.payload
                await ws.send_json(
                    {
                        "type": "compiled",
                        "model_name": snap["model_name"],
                        "model_version": snap["model_version"],
                        "program_sha256": snap["program_sha256"],
                        "seed_decimal": str(prog["seed"]),
                        "calibrated": snap["calibrated"],
                        "passport_sha256": prog["passport_sha256"],
                        "iaf_source_record_id": prog["iaf_source_record_id"],
                        "breath_resonance_source_record_id": prog[
                            "breath_resonance_source_record_id"
                        ],
                        "illustrative": snap["illustrative"],
                        "data": snap,
                    }
                )

            elif action == "observe":
                if not isinstance(bridge, CompiledKuramotoBridge):
                    await ws.send_json(
                        {"type": "error", "msg": "compiled solver required for observations"}
                    )
                    continue
                try:
                    obs_entries = _parse_ws_observations(msg)
                    bridge.set_observations(obs_entries)
                except CompiledKuramotoRefusalError as exc:
                    await ws.send_json({"type": "error", "msg": str(exc)})
                    continue
                await ws.send_json(
                    {
                        "type": "observations_updated",
                        "active_observations": bridge.snapshot()["active_observations"],
                    }
                )

            elif action == "step":
                if bridge is None:
                    await ws.send_json({"type": "error", "msg": "not initialized"})
                    continue
                try:
                    steps_req = _positive_integer(msg, "n_steps", 1)
                    snap_data = await run_in_threadpool(_snapshot_payload, bridge, steps_req)
                except ValueError as exc:
                    await ws.send_json({"type": "error", "msg": str(exc)})
                    continue
                snap_type = (
                    "compiled_snapshot"
                    if isinstance(bridge, CompiledKuramotoBridge)
                    else "upde_snapshot"
                )
                await ws.send_json({"type": snap_type, "data": snap_data})
                await ws.send_json({"type": "audio_mapping", "data": bridge.audio_mapping()})
                if msg.get("include_topology") is True:
                    try:
                        topo = await run_in_threadpool(bridge.topology_summary)
                    except (ValueError, RuntimeError):
                        await ws.send_json(
                            {
                                "type": "error",
                                "msg": "Topological persistence summary is currently unavailable",
                            }
                        )
                    else:
                        await ws.send_json({"type": "topology_snapshot", "data": topo})

            elif action == "run":
                if bridge is None:
                    await ws.send_json({"type": "error", "msg": "not initialized"})
                    continue
                try:
                    total = _positive_integer(msg, "n_steps", 100)
                    emit_every = _positive_integer(msg, "emit_every", 10)
                    if total > 100_000:
                        raise ValueError("n_steps must be between 1 and 100000")
                except ValueError as exc:
                    await ws.send_json({"type": "error", "msg": str(exc)})
                    continue
                snap_type = (
                    "compiled_snapshot"
                    if isinstance(bridge, CompiledKuramotoBridge)
                    else "upde_snapshot"
                )
                done = 0
                while done < total:
                    chunk = min(emit_every, total - done)
                    snap_data = await run_in_threadpool(_snapshot_payload, bridge, chunk)
                    done += chunk
                    await ws.send_json({"type": snap_type, "data": snap_data})
                await ws.send_json(
                    {
                        "type": "run_complete",
                        "total_steps": done,
                        "audio_mapping": bridge.audio_mapping(),
                    }
                )

            elif action == "sec":
                if bridge is None:
                    await ws.send_json({"type": "error", "msg": "not initialized"})
                    continue
                try:
                    sec = await run_in_threadpool(bridge.evaluate_sec, msg.get("dt", 0.01))
                except ValueError as exc:
                    await ws.send_json({"type": "error", "msg": str(exc)})
                    continue
                except RuntimeError:
                    await ws.send_json(
                        {"type": "error", "msg": "SEC not available for current configuration"}
                    )
                    continue
                await ws.send_json({"type": "sec_snapshot", "data": asdict(sec)})

            elif action == "topology":
                if bridge is None:
                    await ws.send_json({"type": "error", "msg": "not initialized"})
                    continue
                raw_sub = msg.get("subsample_max", DEFAULT_TOPOLOGY_SUBSAMPLE_MAX)
                raw_budget = msg.get("budget_ms", DEFAULT_TOPOLOGY_BUDGET_MS)
                try:
                    topo = await run_in_threadpool(
                        bridge.topology_summary,
                        subsample_max=raw_sub,
                        budget_ms=raw_budget,
                    )
                except ValueError as exc:
                    await ws.send_json({"type": "error", "msg": str(exc)})
                    continue
                except RuntimeError:
                    await ws.send_json(
                        {
                            "type": "error",
                            "msg": "Topological persistence summary is currently unavailable",
                        }
                    )
                    continue
                await ws.send_json({"type": "topology_snapshot", "data": topo})

            elif action == "audio":
                if bridge is None:
                    await ws.send_json({"type": "error", "msg": "not initialized"})
                    continue
                await ws.send_json({"type": "audio_mapping", "data": bridge.audio_mapping()})

            elif action == "reset":
                if bridge is not None:
                    await run_in_threadpool(bridge.reset)
                await ws.send_json({"type": "reset"})

            else:
                await ws.send_json({"type": "error", "msg": f"unknown action: {action}"})

    except WebSocketDisconnect:
        pass
