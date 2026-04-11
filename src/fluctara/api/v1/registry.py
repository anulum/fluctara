# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Registry
"""Lazy router registry — defers module imports until create_app() calls load()."""

from __future__ import annotations

import importlib
from typing import Any


class LazyRouter:
    __slots__ = ("_module", "_attr", "_router")

    def __init__(self, module: str, attr: str = "router"):
        self._module = module
        self._attr = attr
        self._router = None

    def load(self) -> Any:
        if self._router is None:
            mod = importlib.import_module(self._module)
            self._router = getattr(mod, self._attr)
        return self._router


# fmt: off
ROUTERS: list[LazyRouter] = [
    LazyRouter("fluctara.api.v1.auth"),
    LazyRouter("fluctara.api.v1.audio"),
    LazyRouter("fluctara.api.v1.arsis"),
    LazyRouter("fluctara.api.v1.predictor"),
    LazyRouter("fluctara.api.v1.breathpacer"),
    LazyRouter("fluctara.api.v1.wearablescompat"),
    LazyRouter("fluctara.api.v1.monitorcompat"),
    LazyRouter("fluctara.api.v1.researchexport"),
    LazyRouter("fluctara.api.v1.closedloopcompat"),
    LazyRouter("fluctara.api.v1.adaptivecompat"),
    LazyRouter("fluctara.api.v1.arsisclosedloop"),
    LazyRouter("fluctara.api.v1.clinicalprotocolscompat"),
    LazyRouter("fluctara.api.v1.advancedsleepcompat"),
    LazyRouter("fluctara.api.v1.clinicalexpansioncompat"),
    LazyRouter("fluctara.api.v1.aivoicecompat"),
    LazyRouter("fluctara.api.v1.immersivecompat"),
    LazyRouter("fluctara.api.v1.voicecompat"),
    LazyRouter("fluctara.api.v1.mobilepwacompat"),
    LazyRouter("fluctara.api.v1.localizationcompat"),
    LazyRouter("fluctara.api.v1.phasestatuscompat"),
    LazyRouter("fluctara.api.v1.spatialcompat"),
    LazyRouter("fluctara.api.v1.vibranaentrainmentcompat"),
    LazyRouter("fluctara.api.v1.focuscalmcompat"),
    LazyRouter("fluctara.api.v1.apollocompat"),
    LazyRouter("fluctara.api.v1.hardwarev2compat"),
    LazyRouter("fluctara.api.v1.xrcompat"),
    LazyRouter("fluctara.api.v1.cgmcompat"),
    LazyRouter("fluctara.api.v1.webxrcompat"),
    LazyRouter("fluctara.api.v1.devicescompat", "router_v1"),
    LazyRouter("fluctara.api.v1.devicescompat", "router_v3"),
    LazyRouter("fluctara.api.v1.coachcompat", "router_v2"),
    LazyRouter("fluctara.api.v1.coachcompat", "router_v3"),
    LazyRouter("fluctara.api.v1.aicontentcompat"),
    LazyRouter("fluctara.api.v1.aicompat"),
    LazyRouter("fluctara.api.v1.advancedaicompat"),
    LazyRouter("fluctara.api.v1.aigencompat"),
    LazyRouter("fluctara.api.v1.analyticscompat"),
    LazyRouter("fluctara.api.v1.healthanalyticscompat"),
    LazyRouter("fluctara.api.v1.wellnessaicompat"),
    LazyRouter("fluctara.api.v1.parameterscompat"),
    LazyRouter("fluctara.api.v1.phase14compat"),
    LazyRouter("fluctara.api.v1.protocolscompat"),
    LazyRouter("fluctara.api.v1.naturallanguagecompat"),
    LazyRouter("fluctara.api.v1.datacompat"),
    LazyRouter("fluctara.api.v1.reportingcompat"),
    LazyRouter("fluctara.api.v1.clinicalcorecompat"),
    LazyRouter("fluctara.api.v1.researchcorecompat"),
    LazyRouter("fluctara.api.v1.clinicalcertcompat"),
    LazyRouter("fluctara.api.v1.researchcompat"),
    LazyRouter("fluctara.api.v1.clinicalcompat"),
    LazyRouter("fluctara.api.v1.genuscompat"),
    LazyRouter("fluctara.api.v1.scipcompat"),
    LazyRouter("fluctara.api.v1.hubcompat", "router_v4"),
    LazyRouter("fluctara.api.v1.hubcompat", "router_v3_hub"),
    LazyRouter("fluctara.api.v1.scpncompat"),
    LazyRouter("fluctara.api.v1.ssgfcompat"),
    LazyRouter("fluctara.api.v1.mobilecompat"),
    LazyRouter("fluctara.api.v1.enterprisecompat"),
    LazyRouter("fluctara.api.v1.cloudcompat"),
    LazyRouter("fluctara.api.v1.monitoringcompat"),
    LazyRouter("fluctara.api.v1.clinical"),
    LazyRouter("fluctara.api.v1.closedloop"),
    LazyRouter("fluctara.api.v1.biometrics"),
    LazyRouter("fluctara.api.v1.phase6a", "eeg_router"),
    LazyRouter("fluctara.api.v1.phase14"),
    LazyRouter("fluctara.api.v1.entrainment"),
    LazyRouter("fluctara.api.v1.evs"),
    LazyRouter("fluctara.api.v1.intelligence"),
    LazyRouter("fluctara.api.v1.phase6a", "effectiveness_router"),
    LazyRouter("fluctara.api.v1.scpn"),
    LazyRouter("fluctara.api.v1.sessions"),
    LazyRouter("fluctara.api.v1.ssgf"),
    LazyRouter("fluctara.api.v1.devices"),
    LazyRouter("fluctara.api.v1.protocols"),
    LazyRouter("fluctara.api.v1.phase6a", "gamma_router"),
    LazyRouter("fluctara.api.v1.analytics"),
    LazyRouter("fluctara.api.v1.content"),
    LazyRouter("fluctara.api.v1.cymatics"),
    LazyRouter("fluctara.api.v1.sleep"),
    LazyRouter("fluctara.api.v1.immersive"),
    LazyRouter("fluctara.api.v1.voiceai"),
    LazyRouter("fluctara.api.v1.datacollection"),
    LazyRouter("fluctara.api.v1.hub"),
    LazyRouter("fluctara.api.v1.multitenant"),
    LazyRouter("fluctara.api.v1.expansion"),
    LazyRouter("fluctara.api.v1.protocolgen"),
    LazyRouter("fluctara.api.v1.reporting"),
    LazyRouter("fluctara.api.v1.collab"),
    LazyRouter("fluctara.api.v1.predictive"),
    LazyRouter("fluctara.api.v1.privacy"),
    LazyRouter("fluctara.api.v1.cgp", "cgp_router"),
    LazyRouter("fluctara.api.v1.cgp", "sw_alerts_router"),
    LazyRouter("fluctara.api.v1.cgp", "group_router"),
    LazyRouter("fluctara.api.v1.cgp", "edu_router"),
    LazyRouter("fluctara.api.v1.cgp", "kb_router"),
    LazyRouter("fluctara.api.v1.cgp", "coach_router"),
    LazyRouter("fluctara.api.v1.cgp", "cgm_router"),
    LazyRouter("fluctara.api.v1.notifications"),
    LazyRouter("fluctara.api.v1.marketplace"),
    LazyRouter("fluctara.api.v1.federated"),
    LazyRouter("fluctara.api.v1.webxr"),
    LazyRouter("fluctara.api.v1.somatic"),
    LazyRouter("fluctara.api.v1.research"),
    LazyRouter("fluctara.api.v1.sdk"),
    LazyRouter("fluctara.api.v1.i18n"),
    LazyRouter("fluctara.api.v1.voice"),
    LazyRouter("fluctara.api.v1.researchcollab"),
    LazyRouter("fluctara.api.v1.globalexp"),
    LazyRouter("fluctara.api.v1.advancedai"),
    LazyRouter("fluctara.api.v1.community"),
    LazyRouter("fluctara.api.v1.clinicalcert"),
    LazyRouter("fluctara.api.v1.hardwarev2"),
    LazyRouter("fluctara.api.v1.enterprise"),
    LazyRouter("fluctara.api.v1.mobile"),
    LazyRouter("fluctara.api.v1.therapy"),
    LazyRouter("fluctara.api.v1.fnirs"),
    LazyRouter("fluctara.api.v1.gamification"),
    LazyRouter("fluctara.api.v1.clinicalvalidation"),
    LazyRouter("fluctara.api.v1.wellnessai"),
    LazyRouter("fluctara.api.v1.orchestrator"),
    LazyRouter("fluctara.api.v1.personalization"),
    LazyRouter("fluctara.api.v1.temporal"),
    LazyRouter("fluctara.api.v1.cosmic"),
    LazyRouter("fluctara.api.v1.spaceweather"),
    LazyRouter("fluctara.api.v1.spaceweather", "compat_router"),
    LazyRouter("fluctara.api.v1.crossmodal"),
    LazyRouter("fluctara.api.v1.membership"),
    LazyRouter("fluctara.api.v1.sync"),
    LazyRouter("fluctara.api.v1.presets"),
    LazyRouter("fluctara.api.v1.onboarding"),
    LazyRouter("fluctara.api.v1.profileio"),
    LazyRouter("fluctara.api.v1.billing"),
    LazyRouter("fluctara.api.v1.discovery"),
    LazyRouter("fluctara.api.v1.lazarus"),
    LazyRouter("fluctara.api.v1.vibrana"),
    LazyRouter("fluctara.api.v1.atlas"),
    LazyRouter("fluctara.api.v1.genus"),
]

WS_ROUTERS: list[LazyRouter] = [
    LazyRouter("fluctara.ws.evs"),
    LazyRouter("fluctara.ws.entrainment"),
    LazyRouter("fluctara.ws.scpn"),
    LazyRouter("fluctara.ws.ssgf"),
    LazyRouter("fluctara.ws.closedloop"),
    LazyRouter("fluctara.ws.devices"),
    LazyRouter("fluctara.ws.orchestrator"),
    LazyRouter("fluctara.ws.notifications"),
    LazyRouter("fluctara.ws.group_session"),
    LazyRouter("fluctara.ws.cymatics"),
    LazyRouter("fluctara.ws.breath_pacer"),
    LazyRouter("fluctara.ws.lazarus"),
    LazyRouter("fluctara.ws.vibrana"),
    LazyRouter("fluctara.ws.sessions"),
]
# fmt: on
