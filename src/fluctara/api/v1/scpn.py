# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Scpn
"""Account-isolated REST routes for the SCPN solver and frequency catalogues.

Exposes the classic 16-layer UPDE solver, compiled Kuramoto-Sakaguchi-PRC
programs, parameter knowledge search, and frequency-band catalogues.
"""

from __future__ import annotations

import logging
import math
import os
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from typing import Any, Final, Literal, TypeGuard

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.db.deps import Session, get_db
from fluctara.protocols.schumann import SCHUMANN_FUNDAMENTAL_HZ, SCHUMANN_HARMONICS_HZ
from fluctara.scpn.bridge import (
    _HAS_RUST,
    DEFAULT_TOPOLOGY_BUDGET_MS,
    DEFAULT_TOPOLOGY_SUBSAMPLE_MAX,
    MAX_TOPOLOGY_BUDGET_MS,
    MAX_TOPOLOGY_SUBSAMPLE_MAX,
    CompiledKuramotoBridge,
    SCPNBridge,
    StochasticSCPNBridge,
    classify_brainwave_band,
)
from fluctara.scpn.calibration_access import CompileChoices
from fluctara.scpn.consent import (
    ProgrammeState,
    ProgrammeWithdrawn,
    carries_calibration,
    forget_programmes,
    track_programme,
)
from fluctara.scpn.knowledge import KnowledgeStore
from fluctara.scpn.kuramoto_compiler import (
    CompiledKuramotoRefusalError,
    EmpiricalConnectivitySummary,
    EstimatorLiteral,
    KuramotoProtocolCompiler,
    ObjectiveLiteral,
    resolve_account_calibration,
    resolve_seed_value,
)
from fluctara.scpn.refusals import SCPNParameterRefusal
from fluctara.scpn.solver_adapter import (
    SCPN_ENGINE_UNAVAILABLE,
    SCPNSolverAdapter,
    load_scpn_solver_adapter,
)

router = APIRouter(prefix="/api/v1/scpn", tags=["scpn"])
logger = logging.getLogger(__name__)

SCPN_ENGINE_REFUSED: Final = "The SCPN engine refused this request."
"""Caller text for a ``ValueError`` that is not an authored :class:`SCPNParameterRefusal`."""


def _engine_refusal(exc: ValueError) -> HTTPException:
    """Log an engine ``ValueError`` nobody authored for callers; return the fixed 422.

    The native engine, the external UPDE solver and numeric libraries raise ``ValueError``
    with their own text, which can name internals. Only authored parameter refusals
    keep their sentence; this keeps the status and replaces the text.
    """
    logger.warning("SCPN engine refused a request: %s", exc)
    return HTTPException(status_code=422, detail=SCPN_ENGINE_REFUSED)


_AnyBridge = SCPNBridge | StochasticSCPNBridge | CompiledKuramotoBridge | SCPNSolverAdapter

MAX_ACCOUNT_BRIDGES: Final = 256
BRIDGE_IDLE_TTL_S: Final = 3600.0

_SOLFEGGIO_FREQUENCIES: tuple[float, ...] = (
    174.0,
    285.0,
    396.0,
    417.0,
    528.0,
    639.0,
    741.0,
    852.0,
    963.0,
)

_SCHUMANN_HARMONICS: tuple[float, ...] = SCHUMANN_HARMONICS_HZ
_SCHUMANN_FUNDAMENTAL_HZ = SCHUMANN_FUNDAMENTAL_HZ


@dataclass
class _AccountBridgeSlot:
    """Per-account SCPN or compiled Kuramoto solver slot."""

    bridge: _AnyBridge
    source: str
    last_used_s: float
    choices: CompileChoices | None = None
    lock: threading.RLock = field(default_factory=threading.RLock)


def _construct_default_bridge() -> tuple[_AnyBridge, str]:
    if _HAS_RUST:
        return SCPNBridge(), "rust"

    codebase_path = os.environ.get("SCPN_CODEBASE_PATH")
    if not codebase_path:
        logger.warning("SCPN engine unavailable: build fluctara_engine or set SCPN_CODEBASE_PATH")
        raise HTTPException(status_code=503, detail=SCPN_ENGINE_UNAVAILABLE)
    try:
        adapter = load_scpn_solver_adapter(codebase_path)
    except RuntimeError as exc:
        logger.warning("SCPN engine unavailable: %s", exc)
        raise HTTPException(status_code=503, detail=SCPN_ENGINE_UNAVAILABLE) from exc
    return adapter, f"python:{codebase_path}"


class _ScpnBridgeRegistry:
    """Bounded, idle-expiring, thread-safe per-account solver registry."""

    def __init__(
        self,
        *,
        max_accounts: int = MAX_ACCOUNT_BRIDGES,
        idle_ttl_s: float = BRIDGE_IDLE_TTL_S,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._max_accounts = max_accounts
        self._idle_ttl_s = idle_ttl_s
        self._clock = clock
        self._lock = threading.RLock()
        self._slots: OrderedDict[str, _AccountBridgeSlot] = OrderedDict()

    def _prune_locked(self, now: float) -> None:
        expired = [
            uid for uid, slot in self._slots.items() if now - slot.last_used_s > self._idle_ttl_s
        ]
        for uid in expired:
            del self._slots[uid]
        while len(self._slots) > self._max_accounts:
            self._slots.popitem(last=False)

    def get_or_create(self, user_id: str) -> _AccountBridgeSlot:
        """Return ``user_id``'s active bridge slot, creating a default UPDE bridge if absent."""
        with self._lock:
            now = self._clock()
            self._prune_locked(now)
            existing = self._slots.get(user_id)
            if existing is not None:
                existing.last_used_s = now
                self._slots.move_to_end(user_id)
                return existing

        bridge, source = _construct_default_bridge()
        with self._lock:
            now = self._clock()
            self._prune_locked(now)
            existing = self._slots.get(user_id)
            if existing is not None:
                existing.last_used_s = now
                self._slots.move_to_end(user_id)
                return existing
            slot = _AccountBridgeSlot(bridge=bridge, source=source, last_used_s=now)
            self._slots[user_id] = slot
            self._prune_locked(now)
            return slot

    def set(
        self, user_id: str, bridge: _AnyBridge, source: str, choices: CompileChoices | None = None
    ) -> _AccountBridgeSlot:
        """Install or replace ``user_id``'s solver instance atomically."""
        with self._lock:
            now = self._clock()
            self._prune_locked(now)
            slot = _AccountBridgeSlot(
                bridge=bridge, source=source, last_used_s=now, choices=choices
            )
            self._slots[user_id] = slot
            self._slots.move_to_end(user_id)
            self._prune_locked(now)
            return slot

    def peek(self, user_id: str) -> _AccountBridgeSlot | None:
        """Return ``user_id``'s slot without constructing a new bridge if absent."""
        with self._lock:
            now = self._clock()
            self._prune_locked(now)
            slot = self._slots.get(user_id)
            if slot is not None:
                slot.last_used_s = now
                self._slots.move_to_end(user_id)
        # Publication takes the journal before the registry. Never query the
        # journal under the registry lock or the two paths could deadlock.
        if slot is not None and slot.choices is not None:
            try:
                slot.choices.verify()
            except ProgrammeWithdrawn:
                self._discard(user_id, slot)
                return None
        return slot

    def _discard(self, user_id: str, slot: _AccountBridgeSlot) -> None:
        """Remove only the invalidated instance, preserving any racing replacement."""
        with self._lock:
            if self._slots.get(user_id) is slot:
                del self._slots[user_id]

    @contextmanager
    def using(self, user_id: str, slot: _AccountBridgeSlot) -> Iterator[None]:
        """Check permission after taking the solver lock and again before returning data."""
        with slot.lock:
            if slot.choices is None:
                yield
                return
            try:
                slot.choices.verify()
                yield
                slot.choices.verify()
            except ProgrammeWithdrawn:
                self._discard(user_id, slot)
                raise HTTPException(409, "Calibration consent changed during solver use") from None

    def erase_user(self, user_id: str) -> bool:
        """Delete ``user_id``'s in-memory solver state; return ``True`` when present."""
        with self._lock:
            return self._slots.pop(user_id, None) is not None

    def erase_compiled(self, user_id: str) -> bool:
        """Delete ``user_id``'s compiled Kuramoto program; a UPDE simulation bridge stays."""
        with self._lock:
            slot = self._slots.get(user_id)
            if slot is None or not isinstance(slot.bridge, CompiledKuramotoBridge):
                return False
            del self._slots[user_id]
            return True

    def clear(self) -> None:
        """Remove all per-account solver instances."""
        with self._lock:
            self._slots.clear()

    def size(self) -> int:
        """Return the number of currently retained account slots after idle pruning."""
        with self._lock:
            self._prune_locked(self._clock())
            return len(self._slots)


_registry = _ScpnBridgeRegistry()


def erase_user_bridge(user_id: str) -> bool:
    """Forget any retained in-memory SCPN or compiled Kuramoto state for ``user_id``."""
    removed = forget_programmes(user_id)
    return _registry.erase_user(user_id) or removed > 0


def forget_compiled_bridge(user_id: str, db: Session) -> int:
    """Drop compiled Kuramoto programmes and return the HTTP and socket total.

    A compiled program can carry the calibration passport's measured anchors and empirical
    connectivity weights from recordings, so the ``PUR-BIOMETRIC`` withdrawal calls this
    through :data:`fluctara.privacy.biometric_retention.BIOMETRIC_FORGETTERS`. A UPDE
    simulation bridge carries no reading and stays. The registry lives in process memory, so
    ``db`` is not needed.
    """
    del db
    return forget_programmes(user_id) + int(_registry.erase_compiled(user_id))


def clear_scpn_bridges() -> None:
    """Clear all retained per-account SCPN solver instances."""
    _registry.clear()


def get_account_bridge(user_id: str) -> _AnyBridge | None:
    """Inspect ``user_id``'s currently retained bridge without constructing one."""
    slot = _registry.peek(user_id)
    return None if slot is None else slot.bridge


def get_account_bridge_source(user_id: str) -> str | None:
    """Inspect ``user_id``'s currently retained bridge source tag."""
    slot = _registry.peek(user_id)
    return None if slot is None else slot.source


def set_account_bridge(
    user_id: str,
    bridge: _AnyBridge | None,
    source: str = "custom",
) -> None:
    """Set or clear ``user_id``'s retained bridge (intended for isolated test harnesses)."""
    if bridge is None:
        _registry.erase_user(user_id)
    else:
        _registry.set(user_id, bridge, source)


class CompileKuramotoRequest(BaseModel):
    """Request payload for ``POST /api/v1/scpn/compile``.

    Typed ``iaf_hz`` and ``respiratory_resonance_hz`` values act strictly as
    user-entered model anchors; ``calibrated`` is derived exclusively from
    server-owned measurement records.
    """

    model_config = ConfigDict(extra="forbid")

    objective: ObjectiveLiteral = "phase_synchronisation"
    dt_s: float = 0.001
    seed: int = 42
    seed_decimal: str | None = None
    structural_gain: float = 1.2
    empirical_gain: float = 2.0
    noise_sigma: float = 0.20
    phase_frustration_rad: float = 0.05
    axon_velocity_m_s: float = 7.5
    stimulus_drive: float = 0.65
    stimulus_gain_rad_s: float = 3.5
    iaf_hz: float | None = None
    smr_hz: float | None = None
    gamma_hz: float | None = None
    respiratory_resonance_hz: float | None = None
    resting_heart_rate_hz: float | None = None
    left_ear_sl_gain: float | None = None
    right_ear_sl_gain: float | None = None
    cluster_focus_hz: float | None = None
    empirical_estimator: EstimatorLiteral | None = None
    empirical_weights: list[list[float]] | None = None
    empirical_effective_samples: float = 0.0
    empirical_prior_pseudocount: float = 60.0
    target_indices: list[int] | None = None
    cluster_indices: list[int] | None = None
    plasticity_enabled: bool | None = None
    plasticity_eta: float = 0.5
    plasticity_decay: float = 0.35
    metastability_window: int = 64


def _python_snapshot(state: dict[str, Any], step_count: int) -> dict[str, Any]:
    return {
        "theta": state["phases"],
        "t": state["time"],
        "r_global": state["R_global"],
        "step_count": step_count,
    }


def _is_python_live_engine(bridge: object) -> TypeGuard[SCPNSolverAdapter]:
    return isinstance(bridge, SCPNSolverAdapter) or (
        not isinstance(bridge, SCPNBridge | StochasticSCPNBridge | CompiledKuramotoBridge)
        and hasattr(bridge, "initialise")
        and hasattr(bridge, "evolve")
        and hasattr(bridge, "get_state")
        and hasattr(bridge, "step_count")
    )


@router.post("/init")
def scpn_init(
    dt: float = 0.01,
    field_pressure: float = 0.1,
    noise_amplitude: float = 0.05,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    """Initialise the caller's classic 16-layer UPDE solver."""
    if _HAS_RUST:
        try:
            rust_bridge = SCPNBridge(
                dt=dt,
                field_pressure=field_pressure,
                noise_amplitude=noise_amplitude,
            )
        except SCPNParameterRefusal as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except ValueError as exc:
            raise _engine_refusal(exc) from exc
        _registry.set(user_id, rust_bridge, "rust")
        return {"status": "initialized", "has_rust": True, "backend": "rust"}

    _registry.erase_user(user_id)
    slot = _registry.get_or_create(user_id)
    with slot.lock:
        b = slot.bridge
        if not _is_python_live_engine(b):
            raise HTTPException(status_code=500, detail="Unexpected SCPN bridge backend")
        try:
            b.initialise(
                dt=dt,
                field_pressure=field_pressure,
                noise_amplitude=noise_amplitude,
                initial_phases=None,
            )
        except SCPNParameterRefusal as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except ValueError as exc:
            raise _engine_refusal(exc) from exc
    return {
        "status": "initialized",
        "has_rust": False,
        "backend": "python-scpn-codebase",
    }


@router.post("/compile")
def scpn_compile(
    payload: CompileKuramotoRequest = Body(default_factory=CompileKuramotoRequest),
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Compile and activate an account-scoped SHA-256-attested Kuramoto-Sakaguchi-PRC program."""
    with track_programme(user_id) as state:
        revision = state.revision
        choices = CompileChoices(user_id)
        try:
            if carries_calibration(vars(payload)) or payload.empirical_weights is not None:
                choices.bind_collection()
                require_biometric_choice(user_id)
                choices.require_biometrics()
            return _compile_programme(payload, user_id, db, state, revision, choices)
        except ProgrammeWithdrawn:
            raise HTTPException(409, "Calibration was withdrawn during compilation") from None


def _compile_programme(
    payload: CompileKuramotoRequest,
    user_id: str,
    db: Session,
    state: ProgrammeState,
    revision: int,
    choices: CompileChoices,
) -> dict[str, Any]:
    """Resolve authorised inputs and publish only if withdrawal has not intervened."""
    from fluctara.db.field_seal import EncryptionKeyUnavailable, PHISealError
    from fluctara.personalization.calibration_passport import CalibrationPassportConflictError

    empirical: EmpiricalConnectivitySummary | None = None
    if payload.empirical_estimator is not None or payload.empirical_weights is not None:
        if payload.empirical_estimator is None or payload.empirical_weights is None:
            raise HTTPException(
                status_code=422,
                detail="empirical_estimator and empirical_weights must be supplied together",
            )
        empirical = EmpiricalConnectivitySummary(
            estimator=payload.empirical_estimator,
            weights=payload.empirical_weights,
            effective_samples=payload.empirical_effective_samples,
            prior_pseudocount=payload.empirical_prior_pseudocount,
        )
    try:
        resolved_seed = resolve_seed_value(
            payload.seed,
            payload.seed_decimal,
            seed_explicit="seed" in payload.model_fields_set,
        )
        calibration = resolve_account_calibration(
            user_id,
            choices=choices,
            db=db,
            iaf_hz=payload.iaf_hz,
            smr_hz=payload.smr_hz,
            gamma_hz=payload.gamma_hz,
            respiratory_resonance_hz=payload.respiratory_resonance_hz,
            resting_heart_rate_hz=payload.resting_heart_rate_hz,
            left_ear_sl_gain=payload.left_ear_sl_gain,
            right_ear_sl_gain=payload.right_ear_sl_gain,
            cluster_focus_hz=payload.cluster_focus_hz,
        )
        artifact = KuramotoProtocolCompiler.compile(
            objective=payload.objective,
            dt_s=payload.dt_s,
            seed=resolved_seed,
            structural_gain=payload.structural_gain,
            empirical_gain=payload.empirical_gain,
            noise_sigma=payload.noise_sigma,
            phase_frustration_rad=payload.phase_frustration_rad,
            axon_velocity_m_s=payload.axon_velocity_m_s,
            stimulus_drive=payload.stimulus_drive,
            stimulus_gain_rad_s=payload.stimulus_gain_rad_s,
            calibration=calibration,
            empirical_summary=empirical,
            target_indices=payload.target_indices,
            cluster_indices=payload.cluster_indices,
            plasticity_enabled=payload.plasticity_enabled,
            plasticity_eta=payload.plasticity_eta,
            plasticity_decay=payload.plasticity_decay,
            metastability_window=payload.metastability_window,
        )
        compiled_bridge = CompiledKuramotoBridge(artifact)
    except CompiledKuramotoRefusalError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except CalibrationPassportConflictError as exc:
        logger.warning("Stored calibration passport rejected during compile: %s", exc)
        raise HTTPException(
            status_code=409, detail="Stored calibration passport cannot be verified"
        ) from None
    except (EncryptionKeyUnavailable, PHISealError) as exc:
        logger.warning("Calibration passport custody unavailable during compile: %s", exc)
        raise HTTPException(
            status_code=503, detail="Personal calibration passport custody is unavailable"
        ) from None
    except RuntimeError as exc:
        logger.warning("Compiled Kuramoto engine unavailable: %s", exc)
        raise HTTPException(status_code=503, detail=SCPN_ENGINE_UNAVAILABLE) from exc

    prog = artifact.payload
    response = {
        "status": "compiled",
        "has_rust": compiled_bridge.has_rust,
        "backend": compiled_bridge.backend_name,
        "model_name": prog["model_name"],
        "model_version": prog["model_version"],
        "program_sha256": artifact.program_sha256,
        "seed_decimal": str(prog["seed"]),
        "calibrated": artifact.calibrated,
        "passport_sha256": prog["passport_sha256"],
        "iaf_source_record_id": prog["iaf_source_record_id"],
        "breath_resonance_source_record_id": prog["breath_resonance_source_record_id"],
        "illustrative": artifact.illustrative,
        "frequency_recipe": prog["frequency_recipe"],
        "objective": prog["objective"],
        "node_names": prog["node_names"],
        "edge_count": len(prog["edges"]),
        "snapshot": compiled_bridge.snapshot(),
        "audio_mapping": compiled_bridge.audio_mapping(),
    }
    with choices.publishing(), state.publishing(revision):
        _registry.set(user_id, compiled_bridge, compiled_bridge.backend_name, choices)
    return response


@router.post("/step")
def scpn_step(
    n_steps: int = 1,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    """Advance the caller's active SCPN or compiled Kuramoto bridge by ``n_steps``."""
    slot = _registry.get_or_create(user_id)
    with _registry.using(user_id, slot):
        b = slot.bridge
        if _is_python_live_engine(b):
            try:
                state = b.evolve(n_steps=n_steps, method="rk4")
            except SCPNParameterRefusal as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            except ValueError as exc:
                raise _engine_refusal(exc) from exc
            return {
                "snapshot": _python_snapshot(state, b.step_count),
                "audio_mapping": state["audio_params"],
            }
        if isinstance(b, CompiledKuramotoBridge):
            try:
                snap_dict = b.step(n_steps)
            except SCPNParameterRefusal as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            except ValueError as exc:
                raise _engine_refusal(exc) from exc
            return {
                "snapshot": snap_dict,
                "audio_mapping": b.audio_mapping(),
            }
        if isinstance(b, SCPNBridge | StochasticSCPNBridge):
            try:
                snap = b.step(n_steps)
            except SCPNParameterRefusal as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            except ValueError as exc:
                raise _engine_refusal(exc) from exc
            result: dict[str, Any] = {"snapshot": asdict(snap)}
            if isinstance(b, SCPNBridge):
                result["audio_mapping"] = b.audio_mapping()
            return result
    raise HTTPException(status_code=500, detail="Unexpected SCPN bridge backend")


@router.get("/state")
def scpn_state(user_id: str = Depends(get_current_user_id)) -> Any:
    """Return the caller's current phase vector and order parameter(s) without stepping."""
    slot = _registry.get_or_create(user_id)
    with _registry.using(user_id, slot):
        b = slot.bridge
        if _is_python_live_engine(b):
            state = b.get_state()
            return {
                "theta": state["phases"],
                "r_global": state["R_global"],
                "step_count": b.step_count,
            }
        if isinstance(b, CompiledKuramotoBridge):
            return b.snapshot()
        if isinstance(b, SCPNBridge | StochasticSCPNBridge):
            return {
                "theta": b.theta,
                "r_global": b.r_global,
                "step_count": b.step_count,
            }
    raise HTTPException(status_code=500, detail="Unexpected SCPN bridge backend")


@router.get("/audio")
def scpn_audio(user_id: str = Depends(get_current_user_id)) -> Any:
    """Return entrainment audio parameters derived from the caller's active bridge state."""
    slot = _registry.get_or_create(user_id)
    with _registry.using(user_id, slot):
        b = slot.bridge
        if _is_python_live_engine(b):
            return b.get_state()["audio_params"]
        if isinstance(b, SCPNBridge | CompiledKuramotoBridge):
            return b.audio_mapping()
        return {"error": "audio_mapping not available for stochastic bridge"}


@router.get("/sec")
def scpn_sec(
    dt: float = 0.01,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    """Evaluate the SEC Lyapunov functional on the caller's active 16-layer state."""
    slot = _registry.get_or_create(user_id)
    with _registry.using(user_id, slot):
        b = slot.bridge
        if _is_python_live_engine(b):
            raise HTTPException(
                status_code=501,
                detail="SEC not available for Python SCPN live engine",
            )
        if isinstance(b, CompiledKuramotoBridge):
            try:
                sec = b.evaluate_sec(dt)
            except SCPNParameterRefusal as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            except ValueError as exc:
                raise _engine_refusal(exc) from exc
            except RuntimeError as exc:
                raise HTTPException(
                    status_code=501,
                    detail="SEC not available for current compiled SCPN configuration",
                ) from exc
            return asdict(sec)
        if not isinstance(b, SCPNBridge):
            return {"error": "SEC not available for stochastic bridge"}
        try:
            sec = b.evaluate_sec(dt)
        except SCPNParameterRefusal as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except ValueError as exc:
            raise _engine_refusal(exc) from exc
        return asdict(sec)


@router.get("/topology")
def scpn_topology(
    subsample_max: int = Query(DEFAULT_TOPOLOGY_SUBSAMPLE_MAX, ge=2, le=MAX_TOPOLOGY_SUBSAMPLE_MAX),
    budget_ms: float = Query(DEFAULT_TOPOLOGY_BUDGET_MS, ge=0.1, le=MAX_TOPOLOGY_BUDGET_MS),
    user_id: str = Depends(get_current_user_id),
) -> Any:
    """Compute a time-budgeted Vietoris-Rips H0/H1 barcode and ``phi_e`` summary."""
    slot = _registry.get_or_create(user_id)
    with _registry.using(user_id, slot):
        b = slot.bridge
        if not isinstance(b, SCPNBridge | CompiledKuramotoBridge):
            raise HTTPException(
                status_code=501,
                detail="Topological persistence summary is not available for this bridge",
            )
        try:
            return b.topology_summary(subsample_max=subsample_max, budget_ms=budget_ms)
        except RuntimeError as exc:
            raise HTTPException(
                status_code=503,
                detail="Compiled Vietoris-Rips topology kernel is unavailable",
            ) from exc


@router.post("/reset")
def scpn_reset(user_id: str = Depends(get_current_user_id)) -> Any:
    """Reset the caller's active SCPN or compiled Kuramoto bridge to `t = 0`."""
    slot = _registry.peek(user_id)
    if slot is not None:
        with _registry.using(user_id, slot):
            b = slot.bridge
            if _is_python_live_engine(b):
                b.initialise(
                    dt=b.dt,
                    field_pressure=b.field_pressure,
                    noise_amplitude=b.noise_amplitude,
                    initial_phases=None,
                )
            elif isinstance(b, SCPNBridge | CompiledKuramotoBridge):
                b.reset()
            else:
                raise HTTPException(
                    status_code=501,
                    detail="Reset is not available for this SCPN bridge",
                )
    return {"status": "reset"}


_store_lock = threading.RLock()
_store: KnowledgeStore | None = None


def _get_store() -> KnowledgeStore:
    global _store
    with _store_lock:
        if _store is None:
            _store = KnowledgeStore()
        return _store


@router.get("/knowledge/search")
def search_knowledge(query: str) -> Any:
    """Search the SCPN parameter knowledge catalogue."""
    with _store_lock:
        s = _get_store()
        result = s.retrieve(query)
    return {"query": query, "result": result}


@router.post("/knowledge/sync")
def sync_knowledge() -> Any:
    """Synchronise the in-memory knowledge store from the parameter catalogue."""
    with _store_lock:
        s = _get_store()
        count = s.load_from_catalogue()
    return {"status": "synced", "parameters_loaded": count}


@router.get("/solfeggio-frequencies")
def scpn_solfeggio_frequencies() -> Any:
    """Return the Solfeggio tone frequency catalogue."""
    return {
        "frequencies": list(_SOLFEGGIO_FREQUENCIES),
        "count": len(_SOLFEGGIO_FREQUENCIES),
    }


@router.get("/schumann-resonance")
def scpn_schumann_resonance() -> Any:
    """Return Earth-ionosphere Schumann resonance harmonic frequencies."""
    return {
        "fundamental_hz": _SCHUMANN_FUNDAMENTAL_HZ,
        "harmonics": list(_SCHUMANN_HARMONICS),
        "count": len(_SCHUMANN_HARMONICS),
    }


@router.get("/layers/frequency-band")
def scpn_layers_frequency_band(
    mode: Literal["upde", "compiled"] = "upde",
    user_id: str = Depends(get_current_user_id),
) -> Any:
    """Return the 16-node frequency-band table for UPDE or the caller's compiled program."""
    if mode == "compiled":
        slot = _registry.peek(user_id)
        if slot is not None and isinstance(slot.bridge, CompiledKuramotoBridge):
            with _registry.using(user_id, slot):
                prog = slot.bridge.artifact.payload
                layers_compiled: list[dict[str, Any]] = []
                for index, (name, omega) in enumerate(
                    zip(prog["node_names"], prog["omega_rad_s"], strict=True), start=1
                ):
                    hz = float(omega) / math.tau
                    layers_compiled.append(
                        {
                            "layer": index,
                            "name": str(name),
                            "omega_rad_s": round(float(omega), 3),
                            "frequency_hz": round(hz, 3),
                            "band": classify_brainwave_band(abs(hz)),
                        }
                    )
                return {"layers": layers_compiled, "count": len(layers_compiled)}

    from fluctara.scpn.parameters import LAYER_NAMES, OMEGA_N

    layers: list[dict[str, Any]] = []
    for index, (name, omega) in enumerate(zip(LAYER_NAMES, OMEGA_N, strict=True), start=1):
        hz = omega / (2.0 * math.pi)
        layers.append(
            {
                "layer": index,
                "name": name,
                "omega_rad_s": round(omega, 3),
                "frequency_hz": round(hz, 3),
                "band": classify_brainwave_band(hz),
            }
        )
    return {"layers": layers, "count": len(layers)}
