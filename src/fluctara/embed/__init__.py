# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Embeddable Regulation SDK
"""Embeddable biometric-triggered regulation SDK.

This package exposes Fluctara's safe-band closed-loop entrainment as a small,
in-process library a third-party app or wearable integration can embed without
the HTTP server, database, or device stack. Feed a :class:`BiometricReading` to
a :class:`RegulationSession` and render the returned
:class:`RegulationDecision`'s beat frequency::

    from fluctara.embed import BiometricReading, RegulationSession

    session = RegulationSession(base_beat_hz=10.0, target_coherence=0.6)
    decision = session.observe(BiometricReading(coherence=0.35))
    render_binaural(decision.target_beat_hz)  # calming shift, clamped to band
"""

from __future__ import annotations

from fluctara.embed.contract import BiometricReading, RegulationDecision
from fluctara.embed.session import RegulationSession

__all__ = ["BiometricReading", "RegulationDecision", "RegulationSession"]
