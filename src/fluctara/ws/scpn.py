# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Scpn
"""SCPN WebSocket endpoint — real-time UPDE and compiled Kuramoto-Sakaguchi-PRC streaming."""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict
from typing import Any, cast

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from fluctara.api.v1.privacy import biometric_choice_refusal_reason
from fluctara.db.deps import Session, get_db
from fluctara.scpn.bridge import (
    _HAS_RUST,
    DEFAULT_TOPOLOGY_BUDGET_MS,
    DEFAULT_TOPOLOGY_SUBSAMPLE_MAX,
    CompiledKuramotoBridge,
    SCPNBridge,
)
from fluctara.scpn.calibration_access import CompileChoices
from fluctara.scpn.consent import (
    ProgrammeState,
    ProgrammeWithdrawn,
    carries_calibration,
    track_programme,
)
from fluctara.scpn.kuramoto_compiler import (
    CompiledKuramotoRefusalError,
    KuramotoProtocolCompiler,
    ObjectiveLiteral,
    resolve_account_calibration,
    resolve_seed_value,
)
from fluctara.scpn.solver_adapter import SCPN_ENGINE_UNAVAILABLE
from fluctara.ws.auth import authenticate_paid_ws, biometric_choice_required_frame
from fluctara.ws.command_frames import receive_command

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
    ws: WebSocket, user_id: str, msg: dict[str, object], state: ProgrammeState, revision: int
) -> CompiledKuramotoBridge:
    """Compile the requested program using calibration resolved for the authenticated user."""
    choices = CompileChoices(user_id)
    if carries_calibration(msg):
        choices.bind_collection()
        reason = biometric_choice_refusal_reason(user_id)
        if reason is not None:
            raise ProgrammeWithdrawn("PUR-BIOMETRIC", reason)
        choices.require_biometrics()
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
            choices=choices,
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
    bridge = CompiledKuramotoBridge(artifact)
    with choices.publishing(), state.publishing(revision):
        state.bridge = bridge
        state.choices = choices
    return bridge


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
    """Stream UPDE or compiled Kuramoto-Sakaguchi-PRC dynamics over an authenticated socket."""
    user_id = await authenticate_paid_ws(ws)
    if user_id is None:
        return
    with track_programme(user_id) as state:
        try:
            while True:
                try:
                    await _handle_message(ws, user_id, state, await receive_command(ws))
                except ProgrammeWithdrawn as exc:
                    frame = biometric_choice_required_frame("withdrawn")
                    if exc.changed_purpose is not None:
                        frame.update(purpose=exc.changed_purpose, reason=exc.reason)
                    await ws.send_json(frame)
        except WebSocketDisconnect:
            pass


_Send = Callable[[dict[str, Any]], Awaitable[None]]
_Bridge = SCPNBridge | CompiledKuramotoBridge


async def _handle_message(
    ws: WebSocket, user_id: str, state: ProgrammeState, msg: dict[str, Any]
) -> None:
    """Keep solver inputs and snapshots local to a single frame, even on an idle socket."""
    action = msg.get("action")
    revision = state.revision
    bridge = state.bridge

    async def send(frame: dict[str, Any]) -> None:
        """Stop output from a discarded solver, including a multi-chunk run."""
        if action == "compile" or isinstance(bridge, CompiledKuramotoBridge):
            await run_in_threadpool(state.verify, revision)
        await ws.send_json(frame)

    if isinstance(bridge, CompiledKuramotoBridge) and action not in ("init", "compile"):
        await run_in_threadpool(state.verify, revision)

    if action == "init":
        # Only the classic solver needs the extension. Keep any active programme.
        if not _HAS_RUST:
            await send(
                {"type": "error", "code": "scpn_engine_unavailable", "msg": SCPN_ENGINE_UNAVAILABLE}
            )
            return
        try:
            bridge = await run_in_threadpool(
                SCPNBridge,
                dt=msg.get("dt", 0.01),
                field_pressure=msg.get("field_pressure", 0.1),
                noise_amplitude=msg.get("noise_amplitude", 0.05),
                initial_theta=msg.get("initial_theta"),
            )
        except ValueError as exc:
            await send({"type": "error", "msg": str(exc)})
            return
        state.bridge = bridge
        state.choices = None
        await send({"type": "initialized"})

    elif action == "compile":
        await _compile(ws, user_id, state, revision, msg, send)
    elif action == "observe":
        await _observe(bridge, msg, send, state, revision)
    else:
        await _control(action, bridge, msg, send)


async def _compile(
    ws: WebSocket,
    user_id: str,
    state: ProgrammeState,
    revision: int,
    msg: dict[str, Any],
    send: _Send,
) -> None:
    """Authorise typed anchors before looking up a passport or building a solver."""
    from fluctara.db.field_seal import EncryptionKeyUnavailable, PHISealError
    from fluctara.personalization.calibration_passport import (
        CalibrationPassportConflictError,
    )

    try:
        bridge = await run_in_threadpool(
            _compile_from_ws_message, ws, user_id, msg, state, revision
        )
    except CompiledKuramotoRefusalError as exc:
        await send({"type": "error", "msg": str(exc)})
        return
    except CalibrationPassportConflictError:
        await send({"type": "error", "msg": "Stored calibration passport cannot be verified"})
        return
    except EncryptionKeyUnavailable, PHISealError:
        await send(
            {
                "type": "error",
                "msg": "Personal calibration passport custody is unavailable",
            }
        )
        return
    except RuntimeError:
        await send({"type": "error", "msg": "Compiled SCPN engine is currently unavailable"})
        return
    snap = bridge.snapshot()
    prog = bridge.artifact.payload
    await send(
        {
            "type": "compiled",
            "model_name": snap["model_name"],
            "model_version": snap["model_version"],
            "program_sha256": snap["program_sha256"],
            "seed_decimal": str(prog["seed"]),
            "calibrated": snap["calibrated"],
            "passport_sha256": prog["passport_sha256"],
            "iaf_source_record_id": prog["iaf_source_record_id"],
            "breath_resonance_source_record_id": prog["breath_resonance_source_record_id"],
            "illustrative": snap["illustrative"],
            "data": snap,
        }
    )


async def _observe(
    bridge: _Bridge | None,
    msg: dict[str, Any],
    send: _Send,
    state: ProgrammeState,
    revision: int,
) -> None:
    """Require the same choice for incoming sensor observations as for typed readings."""
    choices = state.choices
    if not isinstance(bridge, CompiledKuramotoBridge) or choices is None:
        await send({"type": "error", "msg": "compiled solver required for observations"})
        return
    if msg.get("observations"):
        reason = await run_in_threadpool(choices.observation_refusal)
        if reason is not None:
            await send(biometric_choice_required_frame(reason))
            return
    try:
        obs_entries = _parse_ws_observations(msg)
        if obs_entries:
            await run_in_threadpool(state.verify, revision)
        bridge.set_observations(obs_entries)
    except CompiledKuramotoRefusalError as exc:
        await send({"type": "error", "msg": str(exc)})
        return
    await send(
        {
            "type": "observations_updated",
            "active_observations": bridge.snapshot()["active_observations"],
        }
    )


async def _control(
    action: object, bridge: _Bridge | None, msg: dict[str, Any], send: _Send
) -> None:
    """Route solver controls without retaining a snapshot between incoming frames."""
    if action == "reset":
        if bridge is not None:
            await run_in_threadpool(bridge.reset)
        await send({"type": "reset"})
    elif action not in ("step", "run", "sec", "topology", "audio"):
        await send({"type": "error", "msg": f"unknown action: {action}"})
    elif bridge is None:
        await send({"type": "error", "msg": "not initialized"})
    elif action == "step":
        await _step(bridge, msg, send)
    elif action == "run":
        await _run(bridge, msg, send)
    elif action == "sec":
        await _sec(bridge, msg, send)
    elif action == "topology":
        await _topology(bridge, msg, send)
    else:
        await send({"type": "audio_mapping", "data": bridge.audio_mapping()})


async def _step(bridge: _Bridge, msg: dict[str, Any], send: _Send) -> None:
    """Advance the solver and optionally report topology."""
    try:
        steps_req = _positive_integer(msg, "n_steps", 1)
        snap_data = await run_in_threadpool(_snapshot_payload, bridge, steps_req)
    except ValueError as exc:
        await send({"type": "error", "msg": str(exc)})
        return
    snap_type = (
        "compiled_snapshot" if isinstance(bridge, CompiledKuramotoBridge) else "upde_snapshot"
    )
    await send({"type": snap_type, "data": snap_data})
    await send({"type": "audio_mapping", "data": bridge.audio_mapping()})
    if msg.get("include_topology") is True:
        try:
            topo = await run_in_threadpool(bridge.topology_summary)
        except ValueError, RuntimeError:
            await send(
                {
                    "type": "error",
                    "msg": "Topological persistence summary is currently unavailable",
                }
            )
        else:
            await send({"type": "topology_snapshot", "data": topo})


async def _run(bridge: _Bridge, msg: dict[str, Any], send: _Send) -> None:
    """Stream bounded chunks through the withdrawal-aware sender."""
    try:
        total = _positive_integer(msg, "n_steps", 100)
        emit_every = _positive_integer(msg, "emit_every", 10)
        if total > 100_000:
            raise ValueError("n_steps must be between 1 and 100000")
    except ValueError as exc:
        await send({"type": "error", "msg": str(exc)})
        return
    snap_type = (
        "compiled_snapshot" if isinstance(bridge, CompiledKuramotoBridge) else "upde_snapshot"
    )
    done = 0
    while done < total:
        chunk = min(emit_every, total - done)
        snap_data = await run_in_threadpool(_snapshot_payload, bridge, chunk)
        done += chunk
        await send({"type": snap_type, "data": snap_data})
    await send(
        {
            "type": "run_complete",
            "total_steps": done,
            "audio_mapping": bridge.audio_mapping(),
        }
    )


async def _sec(bridge: _Bridge, msg: dict[str, Any], send: _Send) -> None:
    """Evaluate the SEC functional for the active solver."""
    try:
        sec = await run_in_threadpool(bridge.evaluate_sec, msg.get("dt", 0.01))
    except ValueError as exc:
        await send({"type": "error", "msg": str(exc)})
        return
    except RuntimeError:
        await send({"type": "error", "msg": "SEC not available for current configuration"})
        return
    await send({"type": "sec_snapshot", "data": asdict(sec)})


async def _topology(bridge: _Bridge, msg: dict[str, Any], send: _Send) -> None:
    """Compute a time-bounded persistence summary."""
    raw_sub = msg.get("subsample_max", DEFAULT_TOPOLOGY_SUBSAMPLE_MAX)
    raw_budget = msg.get("budget_ms", DEFAULT_TOPOLOGY_BUDGET_MS)
    try:
        topo = await run_in_threadpool(
            bridge.topology_summary,
            subsample_max=raw_sub,
            budget_ms=raw_budget,
        )
    except ValueError as exc:
        await send({"type": "error", "msg": str(exc)})
        return
    except RuntimeError:
        await send(
            {
                "type": "error",
                "msg": "Topological persistence summary is currently unavailable",
            }
        )
        return
    await send({"type": "topology_snapshot", "data": topo})
