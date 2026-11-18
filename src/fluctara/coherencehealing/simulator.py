# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Coherence Healing Simulator
"""Coherence-healing simulator — 16-layer Kuramoto sessions (Lazarus Protocol).

Core mechanics: Kuramoto phase synchronization → global coherence order
parameter Phi → theurgic mode (Phi > 0.95 → 1.75x healing acceleration).
Coupling matrix Knm encodes inter-layer interactions from SCPN theory.

This subsystem is marketed as the **Lazarus Protocol**: the public HTTP
surface (`/api/v1/lazarus`), the `/ws/lazarus` stream, payload keys
(`vibrana_strength`, `theurgic_mode`, ...), the orchestrator's `lazarus`
event key and the static lazarus page keep that brand as a frozen
external contract. Internally the code is named by content (P2 rename,
2026-07-13): package `coherencehealing`, class
`CoherenceHealingSimulator`, Rust twin `HealingKuramoto`.
"""

from __future__ import annotations

import math
import time
import uuid
import zlib
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

import numpy as np
import numpy.typing as npt

try:
    from fluctara_engine import RustCoherenceHealingSimulator

    _HAS_RUST = True
except ImportError:
    _HAS_RUST = False

PHI_THRESHOLD = 0.95
ALPHA_HEAL_MAX = 1.80  # maximum healing acceleration factor
THEURGIC_MULTIPLIER = 1.75

# Reserved owner key for the default (owner=None) slot used by direct in-process
# callers. A NUL byte cannot appear in an authenticated token subject, so this
# never collides with a real owner id.
_ANON_OWNER = "\x00coherencehealing-anon"

# Natural frequencies per SCPN layer (L1–L16, rad/s)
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

# Base coupling strength, decay, calibration anchors — from SCPN parameter catalogue.
# Layer pairs are zero-based array indices, as in ``fluctara.scpn.parameters`` and the
# Rust twin: L1↔L2 = 0.302 is (0, 1). One-based keys put every anchor one layer too high.
K_BASE = 0.45
K_DECAY = 0.3
CALIBRATION = {(0, 1): 0.302, (1, 2): 0.201, (2, 3): 0.252, (3, 4): 0.154}
# Model-specific additive boosts, zero-based (L1↔L16, L5↔L7). The canonical catalogue sets
# these pairs instead of adding to them; that difference is a separate model question.
CROSS_BOOSTS = {(0, 15): 0.05, (4, 6): 0.15}


class HealingTarget(StrEnum):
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
    then the SCPN calibration anchors overwrite their zero-based layer pairs, then the
    model's cross-hierarchy boosts are added; the diagonal stays zero.

    Parameters
    ----------
    n : int
        Number of layers; the anchors and boosts assume the 16-layer hierarchy.

    Returns
    -------
    numpy.ndarray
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
        K[a, b] = val
        K[b, a] = val
    for (a, b), boost in CROSS_BOOSTS.items():
        K[a, b] += boost
        K[b, a] += boost
    return K


@dataclass
class LayerState:
    coherence: float = 0.0
    phase: float = 0.0
    activation: float = 0.0


@dataclass
class HealingSession:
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


class CoherenceHealingSimulator:
    """Consciousness-mediated healing sessions, scoped to their owner.

    A session carries live biometric-driven healing state — the coherence order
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
        return _ANON_OWNER if owner is None else owner

    @staticmethod
    def _seed_for(key: str) -> int:
        """A deterministic per-owner seed so each owner's Kuramoto engine starts
        from its own reproducible phase configuration, independent of the rest."""
        return zlib.crc32(key.encode()) & 0xFFFFFFFF

    @property
    def session(self) -> HealingSession | None:
        return self.session_of(None)

    def session_of(self, owner: str | None = None) -> HealingSession | None:
        return self._sessions.get(self._key(owner))

    @property
    def coupling_matrix(self) -> npt.NDArray[np.float64]:
        return self._Knm

    def phases_of(self, owner: str | None = None) -> npt.NDArray[np.float64] | None:
        """The owner's live Kuramoto phase vector, or ``None`` if no session."""
        return self._phases.get(self._key(owner))

    def restore_session(
        self,
        owner: str | None,
        session: HealingSession,
        phases: npt.NDArray[np.float64],
    ) -> None:
        """Re-seat a previously persisted session and its phase vector in memory.

        Used by :class:`~fluctara.coherencehealing.persistence.PersistedHealingSessions`
        to hydrate an owner's session after a process restart. No Rust engine is
        re-instantiated: the restored phase vector *is* the state, and a hydrated
        session steps on the pure-Python phase law from it (the Rust engine keeps
        its own internal phases, which a fresh seed could not match; the compiled
        healing simulator is not currently shipped, so this branch is inert today).
        """
        key = self._key(owner)
        self._sessions[key] = session
        self._phases[key] = np.asarray(phases, dtype=np.float64)

    def create_session(
        self, target: str = "stress_reduction", owner: str | None = None
    ) -> HealingSession:
        key = self._key(owner)
        session = HealingSession(
            session_id=uuid.uuid4().hex[:16],
            target=HealingTarget(target),
            started_at=time.monotonic(),
            started_at_wall=time.time(),
        )
        if _HAS_RUST:
            rust = RustCoherenceHealingSimulator(seed=self._seed_for(key))
            self._rust_engines[key] = rust
            # Mirror the engine's initial phases so the per-layer phase readout
            # in update() stays consistent with the Rust state it now drives.
            self._phases[key] = np.asarray(rust.phases(), dtype=np.float64)
        else:
            self._phases[key] = np.random.uniform(0, 2 * np.pi, self.N_LAYERS)
        self._sessions[key] = session
        return session

    def update(
        self, dt: float = 0.01, biometric_coherence: float = 0.0, owner: str | None = None
    ) -> dict[str, Any]:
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
        weights = TARGET_WEIGHTS.get(session.target, [1] * 16)
        for i, ls in enumerate(session.layers):
            ls.phase = float(phases[i])
            ls.coherence = float(phi * weights[i] / max(weights))
            ls.activation = 0.2 + 0.8 * ls.coherence * (1 + 0.3 * biometric_coherence)

        self._update_epigenetics(session, phi, biometric_coherence)

        return {
            "phi": round(phi, 4),
            "alpha_heal": round(session.alpha_heal, 3),
            "theurgic_mode": theurgic,
            "vibrana_strength": round(session.vibrana_strength, 3),
        }

    def end_session(self, owner: str | None = None) -> dict[str, Any]:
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

    def _compute_phi(self, key: str) -> float:
        """Global coherence order parameter R = |1/N Σ exp(iθ_n)|.

        Delegates to the owner's Rust engine when available.
        """
        rust = self._rust_engines.get(key)
        if rust is not None:
            return float(rust.compute_phi())
        z = np.mean(np.exp(1j * self._phases[key]))
        return float(np.abs(z))

    def _update_epigenetics(self, session: HealingSession, phi: float, bio: float) -> None:
        markers = session.epigenetic_markers
        markers["telomerase_activation"] = min(
            1.0, markers.get("telomerase_activation", 0) + 0.001 * phi
        )
        markers["nf_kb_suppression"] = min(
            1.0, markers.get("nf_kb_suppression", 0) + 0.001 * phi * (1 + bio)
        )
        markers["bdnf_expression"] = min(1.0, markers.get("bdnf_expression", 0) + 0.0008 * phi)
        markers["sirt1_activation"] = min(1.0, markers.get("sirt1_activation", 0) + 0.0005 * phi)
