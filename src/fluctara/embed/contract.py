# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Regulation Contract
"""Public data contract for the embeddable regulation SDK.

The embeddable SDK deliberately keeps a small, stable surface: a host
application feeds a :class:`BiometricReading` and receives a
:class:`RegulationDecision`. Both are frozen value types so an integrator can
depend on their shape without tracking the internal
:mod:`fluctara.closedloop` regulation machinery. Keeping the contract in its own
module lets :mod:`fluctara.embed.session` evolve while the wire-level shape a
third-party app binds to stays fixed.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class BiometricReading:
    """One biometric coherence sample handed to a regulation session.

    Attributes
    ----------
    coherence : float
        Normalised biometric coherence in ``[0, 1]`` — the single regulation
        signal. A host may derive it from HRV coherence, an edge model, or the
        Rust engine; the SDK is agnostic to its provenance.
    timestamp : float | None
        Optional monotonic timestamp for the reading. Purely informational; the
        regulation cadence is governed by the controller's own update interval,
        not by this field.

    Raises
    ------
    ValueError
        If ``coherence`` falls outside ``[0, 1]``.
    """

    coherence: float
    timestamp: float | None = None

    def __post_init__(self) -> None:
        """Reject out-of-range coherence so bad input fails fast at the edge."""
        if not 0.0 <= self.coherence <= 1.0:
            raise ValueError(f"coherence must be in [0, 1], got {self.coherence!r}")


@dataclass(frozen=True)
class RegulationDecision:
    """The regulation response returned for a single reading or protocol shift.

    Attributes
    ----------
    target_beat_hz : float
        Entrainment beat frequency the host should render next, already clamped
        to the controller's safe band.
    delta_hz : float
        Effective change from the previous beat in hertz. Negative shifts the
        tone lower (calming); positive shifts it higher (activating).
    coherence : float | None
        The driving coherence sample, or ``None`` when the decision came from a
        rule-driven :meth:`~fluctara.embed.session.RegulationSession.apply_protocol_shift`.
    adjusted : bool
        ``True`` when the controller accepted a new adjustment; ``False`` when
        the reading arrived inside the minimum update interval and the beat was
        held.
    at_floor : bool
        ``True`` when the beat is resting on the controller's lower safe bound.
    at_ceiling : bool
        ``True`` when the beat is resting on the controller's upper safe bound.
    rationale : str
        Human-readable explanation an app can surface to the user.
    """

    target_beat_hz: float
    delta_hz: float
    coherence: float | None
    adjusted: bool
    at_floor: bool
    at_ceiling: bool
    rationale: str
