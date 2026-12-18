# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Protocols
"""REST endpoints for clinical protocols (gamma, vagus, HRV, tinnitus) — ORM-backed.

The four ``/…/generate`` routes are queued audio generators: they require an
``Idempotency-Key``, reserve one ``audio_generations`` unit through the durable render
queue and return a 44.1 kHz WAV rendered block by block
(:mod:`fluctara.protocols.protocol_generator_audio`).

The routes live in one module per protocol family, each on its own router:
generated audio, protocol information, templates, individual alpha frequency,
theta-gamma coupling, the autonomic nervous system, the breath pacer and generic
sessions. :data:`router` includes them in that order, which is the order of the former
single module, and the package re-exports every name that module defined.
"""

from __future__ import annotations

from fastapi import APIRouter

from fluctara.api.v1.protocols import (
    ans,
    breath,
    catalogue,
    generated_audio,
    iaf,
    sessions,
    templates,
    theta_gamma,
)
from fluctara.api.v1.protocols.ans import ANSSelectRequest, ans_protocols, ans_select
from fluctara.api.v1.protocols.breath import (
    BreathHRVRequest,
    BreathPatternId,
    BreathStartRequest,
    breath_patterns,
    breath_start,
)
from fluctara.api.v1.protocols.catalogue import (
    BUILTIN_PROTOCOL_TYPES,
    ProtocolType,
    list_protocol_types,
    protocol_info,
)
from fluctara.api.v1.protocols.generated_audio import (
    GENERATOR_SAMPLE_RATE,
    MAX_GENERATE_SECONDS,
    GammaRequest,
    HRVRequest,
    TinnitusRequest,
    VagusRequest,
    generate_gamma,
    generate_hrv,
    generate_tinnitus,
    generate_vagus,
)
from fluctara.api.v1.protocols.iaf import (
    MAX_IAF_SAMPLES,
    IAFEstimateRequest,
    IAFFromEEGRequest,
    iaf_estimate,
    iaf_from_eeg,
)
from fluctara.api.v1.protocols.routing import MAX_EEG_SAMPLE_RATE_HZ
from fluctara.api.v1.protocols.sessions import (
    SessionStartRequest,
    list_sessions,
    start_session,
    stop_session,
)
from fluctara.api.v1.protocols.templates import (
    TemplateAudioBody,
    TemplateAudioRequest,
    advance_template_session,
    generate_template_audio,
    get_template,
    get_template_session,
    list_popular_templates,
    list_template_categories,
    list_templates,
    list_templates_by_category,
    search_templates,
    start_template_session,
    start_template_session_standalone_shape,
    stop_template_session,
)
from fluctara.api.v1.protocols.theta_gamma import (
    DEMO_PAC_BAND_MARGIN_HZ,
    DEMO_PAC_SAMPLE_RATE,
    DEMO_PAC_SAMPLES,
    MAX_PAC_SAMPLES,
    DemoPACRequest,
    PACRequest,
    measure_demo_pac,
    measure_pac,
    theta_gamma_modes,
)

#: The protocol families, in the order their routes are matched and documented.
FAMILIES = (generated_audio, catalogue, templates, iaf, theta_gamma, ans, breath, sessions)

#: Every protocol route, the families included in :data:`FAMILIES` order.
router = APIRouter()
for _family in FAMILIES:
    router.include_router(_family.router)

__all__ = [
    "ANSSelectRequest",
    "BUILTIN_PROTOCOL_TYPES",
    "BreathHRVRequest",
    "BreathPatternId",
    "BreathStartRequest",
    "DEMO_PAC_BAND_MARGIN_HZ",
    "DEMO_PAC_SAMPLES",
    "DEMO_PAC_SAMPLE_RATE",
    "DemoPACRequest",
    "GENERATOR_SAMPLE_RATE",
    "GammaRequest",
    "HRVRequest",
    "IAFEstimateRequest",
    "IAFFromEEGRequest",
    "MAX_EEG_SAMPLE_RATE_HZ",
    "MAX_GENERATE_SECONDS",
    "MAX_IAF_SAMPLES",
    "MAX_PAC_SAMPLES",
    "PACRequest",
    "ProtocolType",
    "SessionStartRequest",
    "TemplateAudioBody",
    "TemplateAudioRequest",
    "TinnitusRequest",
    "VagusRequest",
    "advance_template_session",
    "ans_protocols",
    "ans_select",
    "breath_patterns",
    "breath_start",
    "generate_gamma",
    "generate_hrv",
    "generate_template_audio",
    "generate_tinnitus",
    "generate_vagus",
    "get_template",
    "get_template_session",
    "iaf_estimate",
    "iaf_from_eeg",
    "list_popular_templates",
    "list_protocol_types",
    "list_sessions",
    "list_template_categories",
    "list_templates",
    "list_templates_by_category",
    "measure_demo_pac",
    "measure_pac",
    "protocol_info",
    "router",
    "search_templates",
    "start_session",
    "start_template_session",
    "start_template_session_standalone_shape",
    "stop_session",
    "stop_template_session",
    "theta_gamma_modes",
]
