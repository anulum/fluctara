# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Practice API Surface Records
"""Retained practice compatibility routes awaiting qualified app replacements."""

from __future__ import annotations

from fluctara.api.v1.surface_ledger import ProductArea as _A
from fluctara.api.v1.surface_ledger import RegistrationRecord as _R
from fluctara.api.v1.surface_ledger import SurfaceDisposition as _D

PRACTICE_COMPAT_RECORDS: tuple[_R, ...] = (
    _R(
        "fluctara.api.v1.monitorcompat",
        "router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "Monitor telemetry and protocol controls; "
            "finish app workflow and qualification before retiring routes."
        ),
    ),
    _R(
        "fluctara.api.v1.closedloopcompat",
        "router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "Legacy closed-loop session controls; "
            "finish app workflow and qualification before retiring routes."
        ),
    ),
    _R(
        "fluctara.api.v1.adaptivecompat",
        "router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "Adaptive session configuration; "
            "finish app workflow and qualification before retiring routes."
        ),
    ),
    _R(
        "fluctara.api.v1.advancedsleepcompat",
        "router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "Sleep schedules and session history; "
            "finish app workflow and qualification before retiring routes."
        ),
    ),
    _R(
        "fluctara.api.v1.vibranaentrainmentcompat",
        "router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "VIBRANA entrainment controls; "
            "finish app workflow and qualification before retiring routes."
        ),
    ),
    _R(
        "fluctara.api.v1.parameterscompat",
        "router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "Legacy protocol parameter controls; "
            "finish app workflow and qualification before retiring routes."
        ),
    ),
    _R(
        "fluctara.api.v1.multiprotocolentrainmentcompat",
        "router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "Multi-protocol entrainment controls; "
            "finish app workflow and qualification before retiring routes."
        ),
    ),
    _R(
        "fluctara.api.v1.protocolscompat",
        "router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "Legacy protocol catalogue and sessions; "
            "finish app workflow and qualification before retiring routes."
        ),
    ),
    _R(
        "fluctara.api.v1.genuscompat",
        "router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "Legacy GENUS session controls; "
            "finish app workflow and qualification before retiring routes."
        ),
    ),
    _R(
        "fluctara.api.v1.scpncompat",
        "router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "Legacy SCPN controls; finish app workflow and qualification before retiring routes."
        ),
    ),
    _R(
        "fluctara.api.v1.ssgfcompat",
        "router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "Legacy SSGF field controls; "
            "finish app workflow and qualification before retiring routes."
        ),
    ),
    _R(
        "fluctara.api.v1.cymaticscompat",
        "router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "Legacy cymatic pattern controls; "
            "finish app workflow and qualification before retiring routes."
        ),
    ),
    _R(
        "fluctara.api.v1.adaptiveprotocolcompat",
        "router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "Adaptive protocol controls; "
            "finish app workflow and qualification before retiring routes."
        ),
    ),
    _R(
        "fluctara.api.v1.gamma",
        "router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "Gamma protocol controls; finish app workflow and qualification before retiring routes."
        ),
    ),
    _R(
        "fluctara.api.v1.generationcompat",
        "router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "Legacy audio generation aliases; "
            "finish app workflow and qualification before retiring routes."
        ),
    ),
)
"""Retained selectors; classification does not authorise route retirement."""
