# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Immersive API registration records
"""Classified immersive registrations and their retained consumer contracts.

Disposition records are construction/consumer decisions, not evidence that a
capability is wired, medically validated or deployed. Route order remains in
:mod:`fluctara.api.v1.registry`; unconsumed operations inside IN_APP records
retain their own completion and qualification requirements.
"""

from __future__ import annotations

from fluctara.api.v1.surface_ledger import ProductArea as _A
from fluctara.api.v1.surface_ledger import RegistrationRecord as _R
from fluctara.api.v1.surface_ledger import SurfaceDisposition as _D

IMMERSIVE_REGISTRATION_RECORDS: tuple[_R, ...] = (
    _R(
        "fluctara.api.v1.immersivecompat",
        "router",
        _A.IMMERSIVE,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Integrate the four accounted spatial/noise/ASMR/journey renders "
            "into the shared audio catalogue and player. Bone-conduction "
            "advice remains reference text until a device/output path is "
            "qualified."
        ),
    ),
    _R(
        "fluctara.api.v1.spatialcompat",
        "router",
        _A.IMMERSIVE,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Bring caller-owned geometry/palette/animation scenes into the "
            "visual workspace with explicit save/replay. Reference geometry "
            "and frame counters do not establish audio synchronisation or "
            "emitted-light timing."
        ),
    ),
    _R(
        "fluctara.api.v1.xrcompat",
        "router",
        _A.IMMERSIVE,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Converge private XR sessions, eye streams, spatial configuration "
            "and shared rooms with /api/v1/webxr. Finish actual "
            "headset/browser capture, persistence and shared-room acceptance "
            "before claiming an immersive session works."
        ),
    ),
    _R(
        "fluctara.api.v1.webxrcompat",
        "router",
        _A.IMMERSIVE,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Converge pose/hand/eye/biometric records and shared rooms with "
            "/api/v1/webxr. App reach, real browser/headset acquisition and "
            "source-labelled rendering must precede runtime or physical "
            "qualification claims."
        ),
    ),
    _R(
        "fluctara.api.v1.immersive",
        "router",
        _A.IMMERSIVE,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Bring noise, spatial parameters, journey catalogues and saved "
            "sessions into the shared immersive/player workflow. Complete "
            "actual render/output linkage and source-labelled session "
            "lifecycle, without assuming a headset or bone-conduction "
            "transport."
        ),
    ),
    _R(
        "fluctara.api.v1.webxr",
        "router",
        _A.IMMERSIVE,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Bring persisted caller XR sessions and rooms into an actual "
            "browser/headset workflow. Complete capture/render/audio-source "
            "and multi-client lifecycle; scene/session metadata does not "
            "establish physical tracking or emitted output."
        ),
    ),
)
"""Complete immersive registration classification."""
