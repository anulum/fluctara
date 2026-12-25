# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Coherence Healing Simulator
"""Coherence-healing simulator — 16-layer Kuramoto sessions (Lazarus Protocol).

Core mechanics: Kuramoto phase synchronisation → global coherence order
parameter Phi → theurgic mode (Phi >= 0.95 → 1.75x model multiplier).
Coupling matrix ``Knm`` matches the canonical 16-layer SCPN matrix
(:func:`fluctara.scpn.parameters.build_knm_matrix` and
``fluctara_physics::params::build_knm_matrix``), while ``LAYER_FREQUENCIES``
holds the healing-Kuramoto model's own narrow-band angular rates near
``1 rad/s`` (shared identically with ``fluctara_physics::HealingKuramoto`` and
distinct from ``OMEGA_N``).

This subsystem is marketed as the **Lazarus Protocol**: the public HTTP
surface (``/api/v1/lazarus``), the ``/ws/lazarus`` stream, payload keys
(``vibrana_strength``, ``theurgic_mode``, ...), the orchestrator's ``lazarus``
event key and the static lazarus page keep that brand as a frozen
external contract. Internally the code is named by content (P2 rename,
2026-07-13): package ``coherencehealing``, class
``CoherenceHealingSimulator``, Rust twin ``HealingKuramoto`` (PyO3 class
``RustHealingKuramoto``).
"""

from __future__ import annotations

import importlib.util
import math
import threading
import time
import uuid
import zlib
from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Any

import numpy as np
import numpy.typing as npt

# Fail closed when ``fluctara_engine`` is installed: a missing or stale PyO3
# binding raises ``ImportError`` immediately instead of silently falling back to
# pure Python or failing later with ``AttributeError`` on session hydration.
if TYPE_CHECKING:
    from fluctara_engine import RustHealingKuramoto
elif importlib.util.find_spec("fluctara_engine") is not None:
    from fluctara_engine import RustHealingKuramoto

    if not hasattr(RustHealingKuramoto, "set_phases"):
        raise ImportError(
            "fluctara_engine.RustHealingKuramoto lacks set_phases; rebuild with: "
            "maturin develop --release --locked -m fluctara-rs/crates/fluctara-python/Cargo.toml"
        )
else:
    RustHealingKuramoto = None

_HAS_RUST = RustHealingKuramoto is not None

PHI_THRESHOLD = 0.95
ALPHA_HEAL_MAX = 1.80  # maximum healing acceleration factor
THEURGIC_MULTIPLIER = 1.75

# Reserved owner key for the default (owner=None) slot used by direct in-process
# callers. A NUL byte cannot appear in an authenticated token subject, so this
# never collides with a real owner id.
_ANON_OWNER = "\x00coherencehealing-anon"
_U64_MASK = (1 << 64) - 1
_LCG_MULTIPLIER = 6364136223846793005
_LCG_INCREMENT = 1442695040888963407
_LCG_DIVISOR = float(1 << 31)

# Narrow-band angular rates (rad/s) for the 16-layer healing-Kuramoto model.
# Shared identically with ``fluctara_physics::HealingKuramoto``; distinct from ``OMEGA_N``.
LAYER_FREQUENCIES = np.array(
    [
        1.329,
        1.218,
        1.155,
        1.091,
        1.047,
        1.023,
        1.012,
        1.006,
        1.003,
        1.001,
        1.000,
        0.999,
        0.998,
        0.997,
        0.995,
        0.991,
    ]
)

# Base coupling strength, decay, calibration anchors, and cross-hierarchy pairs —
# matching ``fluctara.scpn.parameters.build_knm_matrix`` and ``fluctara_physics::params``.
# Layer pairs are zero-based array indices: L1↔L2 = 0.302 is (0, 1).
K_BASE = 0.45
K_DECAY = 0.3
CALIBRATION = {(0, 1): 0.302, (1, 2): 0.201, (2, 3): 0.252, (3, 4): 0.154}
# Cross-hierarchy coupling overrides, zero-based (L1↔L16 = 0.05, L5↔L7 = 0.15),
# overwriting the decay baseline identically to the canonical catalogue and Rust twin.
CROSS_BOOSTS = {(0, 15): 0.05, (4, 6): 0.15}


class HealingTarget(StrEnum):
    """Name the simulation presets that select relative layer weights."""

    WOUND_HEALING = "wound_healing"
    IMMUNE_BOOST = "immune_boost"
    CELLULAR_REGENERATION = "cellular_regeneration"
    STRESS_REDUCTION = "stress_reduction"
    COGNITIVE_ENHANCEMENT = "cognitive_enhancement"
    EMOTIONAL_BALANCE = "emotional_balance"
    LONGEVITY = "longevity"


# Layer weight emphasis per healing target
TARGET_WEIGHTS: dict[HealingTarget, list[float]] = {
    HealingTarget.WOUND_HEALING: [1, 1, 2, 1, 2, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1],
    HealingTarget.IMMUNE_BOOST: [1, 1, 1, 1, 3, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1],
    HealingTarget.CELLULAR_REGENERATION: [2, 2, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1],
    HealingTarget.STRESS_REDUCTION: [1, 1, 1, 1, 1, 1, 2, 2, 1, 1, 1, 1, 1, 1, 1, 1],
    HealingTarget.COGNITIVE_ENHANCEMENT: [1, 1, 1, 1, 1, 1, 1, 1, 2, 2, 1, 1, 1, 1, 1, 1],
    HealingTarget.EMOTIONAL_BALANCE: [1, 1, 1, 1, 1, 2, 2, 1, 1, 1, 1, 1, 1, 1, 1, 1],
    HealingTarget.LONGEVITY: [1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 2, 2, 1, 2],
}


def build_coupling_matrix(n: int = 16) -> npt.NDArray[np.float64]:
    """Build the symmetric inter-layer coupling matrix of the healing model.

    Exponential distance decay ``K_BASE * exp(-K_DECAY * |i - j|)`` off the diagonal,
    then the SCPN calibration anchors and cross-hierarchy overrides overwrite their
    zero-based layer pairs (when within ``n``); the diagonal stays zero. For ``n = 16``
    this equals :func:`fluctara.scpn.parameters.build_knm_matrix` and the Rust twin's
    ``fluctara_physics::params::build_knm_matrix`` entry for entry.

    Parameters
    ----------
    n : int
        Number of layers; anchors and cross-hierarchy pairs apply within ``0 .. n - 1``.

    Returns
    -------
    npt.NDArray[np.float64]
        ``n`` by ``n`` symmetric coupling matrix.
    """
    K = np.zeros((n, n))
    for i in range(n):
        for j in range(n):
            if i == j:
                continue
            dist = abs(i - j)
            K[i, j] = K_BASE * math.exp(-K_DECAY * dist)
    for (a, b), val in CALIBRATION.items():
        if a < n and b < n:
            K[a, b] = val
            K[b, a] = val
    for (a, b), override in CROSS_BOOSTS.items():
        if a < n and b < n:
            K[a, b] = override
            K[b, a] = override
    return K


def lcg_initial_phases(seed: int, n: int = 16) -> npt.NDArray[np.float64]:
    """Generate initial Kuramoto phases matching ``HealingKuramoto::randomise_phases`` bit-for-bit.

    Parameters
    ----------
    seed : int
        Unsigned 64-bit integer seed (for example :meth:`CoherenceHealingSimulator._seed_for`).
    n : int
        Number of oscillators to draw sequentially from the 64-bit LCG.

    Returns
    -------
    npt.NDArray[np.float64]
        ``n`` phase angles in ``[0, 2π)`` with exact IEEE-754 ``float64`` parity with Rust.
    """
    state = (seed + 1) & _U64_MASK
    phases = np.empty(n, dtype=np.float64)
    for idx in range(n):
        state = (state * _LCG_MULTIPLIER + _LCG_INCREMENT) & _U64_MASK
        phases[idx] = (((state >> 33) / _LCG_DIVISOR) * 2.0) * math.pi
    return phases


@dataclass
class LayerState:
    """Hold the modelled coherence, phase in radians and activation of one oscillator."""

    coherence: float = 0.0
    phase: float = 0.0
    activation: float = 0.0


@dataclass
class HealingSession:
    """Track the live simulation, its clocks and the latest readout for each layer.

    The marker values are counters derived from the simulation. They carry
    no measurements of gene expression or other biological activity.
    """

    session_id: str = ""
    target: HealingTarget = HealingTarget.STRESS_REDUCTION
    phi: float = 0.0
    alpha_heal: float = 1.0
    theurgic_mode: bool = False
    vibrana_strength: float = 0.85
    adaptation_count: int = 0
    layers: list[LayerState] = field(default_factory=lambda: [LayerState() for _ in range(16)])
    started_at: float = 0.0
    # Wall-clock start (``time.time``), unlike the process-relative ``started_at``
    # (``time.monotonic``). Only the wall clock survives a restart, so it is what
    # persistence records; on hydration ``started_at`` is reconstructed from it so
    # the monotonic elapsed in :meth:`CoherenceHealingSimulator.end_session` stays
    # correct across a process boundary.
    started_at_wall: float = 0.0
    epigenetic_markers: dict[str, float] = field(default_factory=dict)


class UnknownHealingTargetError(ValueError):
    """A healing session was requested for a target that does not exist.

    The text names the allowed targets, so a route can return it to the caller as written.
    """


class CoherenceHealingSimulator:
    """Simulate a separate oscillator network for each session owner.

    A session carries the current simulation state — the coherence order
    parameter Phi, per-layer activation and accumulating epigenetic markers — so
    one account's session must never be readable, mutable or stoppable by another.
    Each session (and its own Kuramoto phase vector) is stored under an owner key;
    the by-owner methods take an opt-in ``owner`` and act only on that owner's
    session, folding a foreign or absent id into the same result an empty store
    returns. ``owner=None`` (the default) uses a single reserved slot, so a direct
    in-process caller — the engine's own unit tests and the session orchestrator,
    each holding a private engine instance — keeps the original single-session
    semantics unchanged. The real entrypoints (the REST routes and the WebSocket)
    always pass the authenticated ``user_id`` as the owner.
    """

    N_LAYERS = 16

    def __init__(self) -> None:
        """Build the coupling matrix and start with no active sessions."""
        self._Knm = build_coupling_matrix(self.N_LAYERS)
        self._sessions: dict[str, HealingSession] = {}
        self._phases: dict[str, npt.NDArray[np.float64]] = {}
        # Per-owner Rust Kuramoto engines (when the compiled extension is
        # present). Each owner's session steps its own engine, mirroring the
        # owner-keyed Python phase vector — a single shared engine would leak
        # one owner's live phase state into another's loop.
        self._rust_engines: dict[str, Any] = {}

    @staticmethod
    def _key(owner: str | None) -> str:
        """Map direct calls without an owner to the reserved local slot."""
        return _ANON_OWNER if owner is None else owner

    @staticmethod
    def _seed_for(key: str) -> int:
        """Derive a reproducible Kuramoto phase seed for each owner."""
        return zlib.crc32(key.encode()) & 0xFFFFFFFF

    @staticmethod
    def _weights_for(target: HealingTarget) -> list[float]:
        """Return floating-point layer weights for the selected preset."""
        return [float(w) for w in TARGET_WEIGHTS.get(target, [1.0] * 16)]

    @property
    def session(self) -> HealingSession | None:
        """Return the live session in the default slot, or ``None`` when empty."""
        return self.session_of(None)

    def session_of(self, owner: str | None = None) -> HealingSession | None:
        """Return the live session for this owner, or ``None`` when absent."""
        return self._sessions.get(self._key(owner))

    @property
    def coupling_matrix(self) -> npt.NDArray[np.float64]:
        """Expose the simulator's 16 by 16 array of coupling strengths."""
        return self._Knm

    def forget_owner(self, owner: str | None) -> int:
        """Remove any in-memory session, phase vector, and native handle for ``owner``."""
        key = self._key(owner)
        removed = int(key in self._sessions or key in self._phases or key in self._rust_engines)
        self._sessions.pop(key, None)
        self._phases.pop(key, None)
        self._rust_engines.pop(key, None)
        return removed

    def phases_of(self, owner: str | None = None) -> npt.NDArray[np.float64] | None:
        """Return the owner's live Kuramoto phase vector, or ``None`` if no session."""
        return self._phases.get(self._key(owner))

    def restore_session(
        self,
        owner: str | None,
        session: HealingSession,
        phases: npt.NDArray[np.float64] | Sequence[float],
    ) -> None:
        """Re-seat a previously persisted session and its phase vector in memory.

        Used by :class:`~fluctara.coherencehealing.persistence.PersistedHealingSessions`
        to hydrate an owner's session after a process restart. When the native
        ``RustHealingKuramoto`` extension is installed, a fresh per-owner Rust
        engine is hydrated via ``set_phases`` and ``set_target_weights``; when
        absent, the identical pure-Python twin resumes from the same wrapped
        phase vector.
        """
        arr = np.asarray(phases, dtype=np.float64)
        if arr.shape != (self.N_LAYERS,):
            raise ValueError("phases must contain exactly 16 entries")
        if not np.all(np.isfinite(arr)):
            raise ValueError("phases must contain only finite radians")
        wrapped = np.mod(arr, 2.0 * math.pi)
        key = self._key(owner)
        if _HAS_RUST:
            rust = RustHealingKuramoto(seed=0)
            rust.set_target_weights(self._weights_for(session.target))
            rust.set_phases(wrapped.tolist())
            self._rust_engines[key] = rust
            self._phases[key] = np.asarray(rust.phases(), dtype=np.float64)
        else:
            self._rust_engines.pop(key, None)
            self._phases[key] = wrapped
        self._sessions[key] = session

    def create_session(
        self, target: str = "stress_reduction", owner: str | None = None
    ) -> HealingSession:
        """Start a fresh session with a reproducible initial phase vector for this owner.

        An unknown preset raises ``UnknownHealingTargetError`` before replacing
        any current session. Other owners keep their state.
        """
        key = self._key(owner)
        try:
            healing_target = HealingTarget(target)
        except ValueError:
            allowed = ", ".join(member.value for member in HealingTarget)
            raise UnknownHealingTargetError(f"target must be one of: {allowed}") from None
        session = HealingSession(
            session_id=uuid.uuid4().hex[:16],
            target=healing_target,
            started_at=time.monotonic(),
            started_at_wall=time.time(),
        )
        seed = self._seed_for(key)
        if _HAS_RUST:
            rust = RustHealingKuramoto(seed=seed)
            rust.set_target_weights(self._weights_for(healing_target))
            self._rust_engines[key] = rust
            # Mirror the engine's initial phases so the per-layer phase readout
            # in update() stays consistent with the Rust state it now drives.
            self._phases[key] = np.asarray(rust.phases(), dtype=np.float64)
        else:
            self._rust_engines.pop(key, None)
            self._phases[key] = lcg_initial_phases(seed, self.N_LAYERS)
        self._sessions[key] = session
        return session

    def update(
        self, dt: float = 0.01, biometric_coherence: float = 0.0, owner: str | None = None
    ) -> dict[str, Any]:
        """Advance one owner by ``dt`` seconds and return rounded simulation values.

        The coherence input affects activation and marker accumulation. The
        phase equations use the layer frequencies and coupling matrix. An
        absent session returns an error without starting one.
        """
        key = self._key(owner)
        session = self._sessions.get(key)
        if session is None:
            return {"error": "no active session"}

        self._evolve_phases(dt, key, biometric_coherence)
        phi = self._compute_phi(key)
        session.phi = phi

        theurgic = phi >= PHI_THRESHOLD
        session.theurgic_mode = theurgic

        alpha = 1.0 + (ALPHA_HEAL_MAX - 1.0) * phi
        if theurgic:
            alpha *= THEURGIC_MULTIPLIER
        session.alpha_heal = min(alpha, ALPHA_HEAL_MAX * THEURGIC_MULTIPLIER)

        session.vibrana_strength = 0.3 + 0.7 * phi

        phases = self._phases[key]
        weights = self._weights_for(session.target)
        max_w = max(1.0, max(weights))
        for i, ls in enumerate(session.layers):
            ls.phase = float(phases[i])
            ls.coherence = float(phi * weights[i] / max_w)
            ls.activation = 0.2 + 0.8 * ls.coherence * (1 + 0.3 * biometric_coherence)

        self._update_epigenetics(session, phi, biometric_coherence)

        return {
            "phi": round(phi, 4),
            "alpha_heal": round(session.alpha_heal, 3),
            "theurgic_mode": theurgic,
            "vibrana_strength": round(session.vibrana_strength, 3),
        }

    def end_session(self, owner: str | None = None) -> dict[str, Any]:
        """Return the final readout and release this owner's live state.

        The legacy fields ``peak_alpha_heal`` and ``theurgic_activated`` reflect
        the last simulation state. Duration is elapsed clock time in seconds.
        An absent session returns an error.
        """
        key = self._key(owner)
        session = self._sessions.get(key)
        if session is None:
            return {"error": "no session"}
        elapsed = time.monotonic() - session.started_at
        summary = {
            "session_id": session.session_id,
            "target": session.target.value,
            "duration_s": round(elapsed, 1),
            "final_phi": round(session.phi, 4),
            "peak_alpha_heal": round(session.alpha_heal, 3),
            "theurgic_activated": session.theurgic_mode,
            "adaptation_count": session.adaptation_count,
            "epigenetic_markers": session.epigenetic_markers,
        }
        del self._sessions[key]
        self._phases.pop(key, None)
        self._rust_engines.pop(key, None)
        return summary

    def _evolve_phases(self, dt: float, key: str, biometric_coherence: float) -> None:
        """Kuramoto step: dθ_n/dt = ω_n + Σ_m K_nm sin(θ_m - θ_n).

        Delegates to the owner's Rust engine when available — stepping it and
        mirroring the advanced phases back so the Python-side per-layer readout
        stays in sync (``biometric_coherence`` is accepted for parity with the
        Rust ``step`` signature; neither path uses it in the phase law).
        """
        rust = self._rust_engines.get(key)
        if rust is not None:
            result = rust.step(dt, biometric_coherence)
            self._phases[key] = np.asarray(result["phases"], dtype=np.float64)
            return
        phases = self._phases[key]
        diff = phases[np.newaxis, :] - phases[:, np.newaxis]
        coupling = np.sum(self._Knm * np.sin(diff), axis=1)
        phases += dt * (LAYER_FREQUENCIES + coupling)
        phases %= 2 * np.pi
        phases[phases < 0.0] += 2 * np.pi

    def _compute_phi(self, key: str) -> float:
        """Global coherence order parameter R = |1/N Σ exp(iθ_n)|.

        Delegates to the owner's Rust engine when available.
        """
        rust = self._rust_engines.get(key)
        if rust is not None:
            return float(rust.compute_phi())
        phases = self._phases[key]
        sin_mean = float(np.sum(np.sin(phases))) / self.N_LAYERS
        cos_mean = float(np.sum(np.cos(phases))) / self.N_LAYERS
        return math.hypot(sin_mean, cos_mean)

    def _update_epigenetics(self, session: HealingSession, phi: float, bio: float) -> None:
        """Accumulate simulated marker values from the latest model state and input."""
        markers = session.epigenetic_markers
        markers["telomerase_activation"] = min(
            1.0, markers.get("telomerase_activation", 0) + 0.001 * phi
        )
        markers["nf_kb_suppression"] = min(
            1.0, markers.get("nf_kb_suppression", 0) + 0.001 * phi * (1 + bio)
        )
        markers["bdnf_expression"] = min(1.0, markers.get("bdnf_expression", 0) + 0.0008 * phi)
        markers["sirt1_activation"] = min(1.0, markers.get("sirt1_activation", 0) + 0.0005 * phi)


def with_provenance(step: dict[str, Any], *, manual: bool) -> dict[str, Any]:
    """Name where the coherence of an advanced step came from.

    Parameters
    ----------
    step : dict[str, Any]
        Answer of the simulator, which is labelled in place.
    manual : bool
        Whether the person supplied the coherence, including zero.

    Returns
    -------
    dict[str, Any]
        The step with ``provenance``; a refused step has no source and stays as it is.
    """
    if "error" not in step:
        step["provenance"] = "manual" if manual else "simulated"
    return step


_shared_engine: CoherenceHealingSimulator | None = None
_shared_engine_lock = threading.Lock()


def shared_engine() -> CoherenceHealingSimulator:
    """Return the one simulator the REST and WebSocket healing routes share in this process.

    Each transport used to hold its own engine. Both hydrate from the same durable row only
    when they hold no live session, so once both held one, each continued from its own copy
    and every save overwrote the other's progress. One engine per process keeps one live
    session per owner.

    Returns
    -------
    CoherenceHealingSimulator
        The process-wide engine, created on first use.
    """
    global _shared_engine
    with _shared_engine_lock:
        if _shared_engine is None:
            _shared_engine = CoherenceHealingSimulator()
        return _shared_engine


def reset_shared_engine() -> None:
    """Drop the in-process working set, as a restart does; durable sessions remain."""
    global _shared_engine
    with _shared_engine_lock:
        _shared_engine = None
