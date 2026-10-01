# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Practice API Surface Records
"""Practice WebSocket registrations and their required application consumers."""

from __future__ import annotations

from fluctara.api.v1.surface_ledger import ProductArea as _A
from fluctara.api.v1.surface_ledger import RegistrationRecord as _R
from fluctara.api.v1.surface_ledger import SurfaceDisposition as _D

PRACTICE_STREAM_RECORDS: tuple[_R, ...] = (
    _R(
        "fluctara.ws.entrainment",
        "router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "Entrainment session controls WebSocket; "
            "finish app workflow and qualification before retiring routes."
        ),
    ),
    _R(
        "fluctara.ws.scpn",
        "router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "SCPN live transport WebSocket; "
            "finish app workflow and qualification before retiring routes."
        ),
    ),
    _R(
        "fluctara.ws.ssgf",
        "router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "SSGF field controls WebSocket; "
            "finish app workflow and qualification before retiring routes."
        ),
    ),
    _R("fluctara.ws.closedloop", "router", _A.PRACTICE, _D.IN_APP),
    _R(
        "fluctara.ws.orchestrator",
        "router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "Session orchestration WebSocket; "
            "finish app workflow and qualification before retiring routes."
        ),
    ),
    _R(
        "fluctara.ws.cymatics",
        "router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "Cymatic pattern generation WebSocket; "
            "finish app workflow and qualification before retiring routes."
        ),
    ),
    _R(
        "fluctara.ws.breath_pacer",
        "router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "Breath-pacer live transport WebSocket; "
            "finish app workflow and qualification before retiring routes."
        ),
    ),
    _R(
        "fluctara.ws.lazarus",
        "router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "Experimental LAZARUS protocol tools WebSocket; "
            "finish app workflow and qualification before retiring routes."
        ),
    ),
    _R(
        "fluctara.ws.vibrana",
        "router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "VIBRANA protocol tools WebSocket; "
            "finish app workflow and qualification before retiring routes."
        ),
    ),
    _R(
        "fluctara.ws.sessions",
        "router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "Live session transport WebSocket; "
            "finish app workflow and qualification before retiring routes."
        ),
    ),
)
"""Retained selectors; classification does not authorise route retirement."""
