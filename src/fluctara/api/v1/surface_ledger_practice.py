# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Practice API Surface Records
"""Canonical practice REST records and composed compatibility/stream records.

Classification is registration-level app ownership, not runtime qualification.
"""

from __future__ import annotations

from fluctara.api.v1.surface_ledger import ProductArea as _A
from fluctara.api.v1.surface_ledger import RegistrationRecord as _R
from fluctara.api.v1.surface_ledger import SurfaceDisposition as _D
from fluctara.api.v1.surface_ledger_practice_compat import PRACTICE_COMPAT_RECORDS
from fluctara.api.v1.surface_ledger_practice_streams import PRACTICE_STREAM_RECORDS

PRACTICE_REGISTRATION_RECORDS: tuple[_R, ...] = (
    _R("fluctara.api.v1.audio", "router", _A.PRACTICE, _D.IN_APP),
    _R("fluctara.api.v1.workspace_references", "router", _A.PRACTICE, _D.IN_APP),
    _R("fluctara.api.v1.studio_projects", "router", _A.PRACTICE, _D.IN_APP),
    _R("fluctara.api.v1.ambient", "router", _A.PRACTICE, _D.IN_APP),
    _R(
        "fluctara.api.v1.arsis",
        "router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "ARSIS session recommendations; "
            "finish app workflow and qualification before retiring routes."
        ),
    ),
    _R("fluctara.api.v1.breathpacer", "router", _A.PRACTICE, _D.IN_APP),
    _R(
        "fluctara.api.v1.arsisclosedloop",
        "router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "ARSIS closed-loop context; "
            "finish app workflow and qualification before retiring routes."
        ),
    ),
    _R("fluctara.api.v1.visual", "router", _A.PRACTICE, _D.IN_APP),
    _R(
        "fluctara.api.v1.chakraassessmentsession",
        "router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "Chakra assessment sessions; "
            "finish app workflow and qualification before retiring routes."
        ),
    ),
    _R(
        "fluctara.api.v1.closedloop",
        "router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "Closed-loop REST controls; "
            "finish app workflow and qualification before retiring routes."
        ),
    ),
    _R(
        "fluctara.api.v1.entrainment",
        "router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "Entrainment REST session controls; "
            "finish app workflow and qualification before retiring routes."
        ),
    ),
    _R("fluctara.api.v1.scpn", "router", _A.PRACTICE, _D.IN_APP),
    _R("fluctara.api.v1.sessions", "router", _A.PRACTICE, _D.IN_APP),
    _R(
        "fluctara.api.v1.ssgf",
        "router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "SSGF field REST controls; "
            "finish app workflow and qualification before retiring routes."
        ),
    ),
    _R("fluctara.api.v1.visual_calibrations", "router", _A.PRACTICE, _D.IN_APP),
    _R("fluctara.api.v1.programmes", "router", _A.PRACTICE, _D.IN_APP),
    _R(
        "fluctara.api.v1.protocol_packages",
        "router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "Protocol-package playback; "
            "finish app workflow and qualification before retiring routes."
        ),
    ),
    _R("fluctara.api.v1.protocols", "router", _A.PRACTICE, _D.IN_APP),
    _R("fluctara.api.v1.stream", "router", _A.PRACTICE, _D.IN_APP),
    _R(
        "fluctara.api.v1.cymatics",
        "router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "Cymatic pattern generation; "
            "finish app workflow and qualification before retiring routes."
        ),
    ),
    _R(
        "fluctara.api.v1.sleep",
        "router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "Sleep protocol controls; finish app workflow and qualification before retiring routes."
        ),
    ),
    _R("fluctara.api.v1.protocolgen", "router", _A.PRACTICE, _D.IN_APP),
    _R("fluctara.api.v1.delivery", "router", _A.PRACTICE, _D.IN_APP),
    _R("fluctara.api.v1.session_history", "router", _A.PRACTICE, _D.IN_APP),
    _R(
        "fluctara.api.v1.chakrafreq",
        "router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "Traditional chakra frequency mappings; "
            "finish app workflow and qualification before retiring routes."
        ),
    ),
    _R(
        "fluctara.api.v1.lif",
        "router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "Leaky integrate-and-fire simulation; "
            "finish app workflow and qualification before retiring routes."
        ),
    ),
    _R(
        "fluctara.api.v1.circadian",
        "router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "Circadian timing and chronotype tools; "
            "finish app workflow and qualification before retiring routes."
        ),
    ),
    _R(
        "fluctara.api.v1.iaf",
        "router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "Individual alpha estimates; "
            "finish app workflow and qualification before retiring routes."
        ),
    ),
    _R(
        "fluctara.api.v1.thetagamma",
        "theta_gamma_router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "Theta-gamma protocol controls; "
            "finish app workflow and qualification before retiring routes."
        ),
    ),
    _R(
        "fluctara.api.v1.somatic",
        "router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "Somatic protocol tools; finish app workflow and qualification before retiring routes."
        ),
    ),
    _R(
        "fluctara.api.v1.orchestrator",
        "router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "Session orchestration; finish app workflow and qualification before retiring routes."
        ),
    ),
    _R("fluctara.api.v1.personal_constraint_compiler", "router", _A.PRACTICE, _D.IN_APP),
    _R(
        "fluctara.api.v1.crossmodal",
        "router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "Cross-modal protocol controls; "
            "finish app workflow and qualification before retiring routes."
        ),
    ),
    _R("fluctara.api.v1.presets", "router", _A.PRACTICE, _D.IN_APP),
    _R(
        "fluctara.api.v1.lazarus",
        "router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "Experimental LAZARUS protocol tools; "
            "finish app workflow and qualification before retiring routes."
        ),
    ),
    _R(
        "fluctara.api.v1.vibrana",
        "router",
        _A.PRACTICE,
        _D.FINISH_THEN_PORT,
        reason=(
            "VIBRANA protocol tools; finish app workflow and qualification before retiring routes."
        ),
    ),
    _R("fluctara.api.v1.genus", "router", _A.PRACTICE, _D.IN_APP),
    *PRACTICE_COMPAT_RECORDS,
    *PRACTICE_STREAM_RECORDS,
)
"""Every practice selector; a retained route is not a qualified app capability."""
