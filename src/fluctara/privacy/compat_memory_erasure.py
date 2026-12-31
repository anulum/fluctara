# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Non-biometric process-memory compatibility store erasure registry
"""What account erasure removes from registered process-memory stores.

Current and compatibility routes keep some per-account records in module
collections and process-local service singletons. These records have their
own erasure hooks alongside the durable stores' rights adapters.
Account erasure runs every hook declared in :data:`COMPAT_MEMORY_ERASERS`
through rights component ``CMP-COMPAT-MEMORY``
(:class:`fluctara.privacy.adapters.CompatMemoryRightsAdapter`, since component
manifest ``2026-11-24.2``), clearing per-account records in the serving process.

Biometric readings in process memory are erased first by ``CMP-BIOMETRIC``
(:data:`fluctara.privacy.biometric_retention.BIOMETRIC_FORGETTERS`). Each
registered hook here removes the subject's remaining process-local records
and returns the count removed from its store.

At runtime, :func:`erase_compat_memory_data` skips any module not currently in
:data:`sys.modules`: a pure process-memory module that was never imported in
the serving process holds no records, and skipping dormant modules preserves
lazy startup and memory budgets. The contract test suite imports and exercises
every declared eraser and audits the compatibility and current route modules.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from importlib import import_module
from types import MappingProxyType
from typing import cast

CompatMemoryEraser = Callable[[str], int]
"""Erase one in-memory compatibility store's records for ``user_id``; return count removed."""

COMPAT_MEMORY_ERASERS: tuple[str, ...] = (
    "fluctara.advancedai.suite:erase_user_data",
    "fluctara.api.v1.advancedai:erase_user_data",
    # Advanced AI compat: birth dates, outcomes, learned patterns, chat history.
    "fluctara.api.v1.advancedaicompat.state:erase_user_data",
    # Protocol tuning compat: remaining non-biometric profiles and sessions.
    "fluctara.api.v1.aicompat:erase_user_data",
    # AI content compat: remaining non-biometric scripts and active sessions.
    "fluctara.api.v1.aicontentcompat:erase_user_data",
    # AI protocol generation compat: blueprints, templates, and outcomes.
    "fluctara.api.v1.aigencompat:erase_user_data",
    # Analytics compat: session summaries, goals, and insights.
    "fluctara.api.v1.analyticscompat.state:erase_user_data",
    "fluctara.api.v1.braincoach:erase_user_data",
    # CGM compat: per-account session state.
    "fluctara.api.v1.cgmcompat:erase_user_data",
    # Clinical certification compat: owned trials and submissions.
    "fluctara.api.v1.clinicalcertcompat:erase_user_data",
    # Clinical trials compat: owned studies, participants, adverse events, compliance, audit.
    "fluctara.api.v1.clinicalcompat:erase_user_data",
    # Cloud sync compat: cloud sessions, backups, shared protocols, and per-account ratings.
    "fluctara.api.v1.cloudcompat:erase_user_data",
    # Coach compat: profiles, session logs, ratings, and v3 sessions.
    "fluctara.api.v1.coachcompat.state:erase_user_data",
    # Collaboration messaging compat: presence, prefs, typing, reactions, messages, channels.
    "fluctara.api.v1.collabmsgcompat:erase_user_data",
    # Community compat: profiles, follows, libraries, protocols, likes, ratings, sessions, chat.
    "fluctara.api.v1.communitycompat:erase_user_data",
    # Content compat: favourites, playlists, play history, played ids, per-account ratings.
    "fluctara.api.v1.contentcompat:erase_user_data",
    # Data collection compat: consents and outcomes.
    "fluctara.api.v1.datacompat:erase_user_data",
    "fluctara.api.v1.educational:erase_user_data",
    # EEG compat: per-account compatibility service instance.
    "fluctara.api.v1.eeg_compat:erase_user_data",
    "fluctara.api.v1.entrainment:erase_user_data",
    # Gamification compat: progress, achievements, leaderboard, friend requests, challenges.
    "fluctara.api.v1.gamificationcompat:erase_user_data",
    # Gamma compat: per-account compatibility service instance.
    "fluctara.api.v1.gamma_compat:erase_user_data",
    # GENUS (v1): no process memory; results are stored under PUR-COGNITIVE
    # (fluctara.clinical.cognitive_results), erased by withdrawal or CMP-GENERIC.
    # GENUS compat: enrollments, sessions, and compliance records.
    "fluctara.api.v1.genuscompat:erase_user_data",
    # i18n compat: user locale preferences and owned accessibility profiles.
    "fluctara.api.v1.i18ncompat:erase_user_data",
    "fluctara.api.v1.immersive:erase_user_data",
    "fluctara.api.v1.intelligence:erase_user_data",
    "fluctara.api.v1.localizationcompat:erase_user_data",
    # Marketplace compat: developers, owned plugins, installs, and reviews.
    "fluctara.api.v1.marketplacecompat:erase_user_data",
    # Mobile compat: registered push notification tokens.
    "fluctara.api.v1.mobilecompat:erase_user_data",
    # Multi-protocol entrainment compat: remaining session settings and cross-modal sync state.
    "fluctara.api.v1.multiprotocolentrainmentcompat:erase_user_data",
    # Natural language compat: per-account conversation histories.
    "fluctara.api.v1.naturallanguagecompat:erase_user_data",
    # The REST centre can own local inbox entries, rules and preferences.
    "fluctara.api.v1.notifications:erase_user_data",
    # Notifications compat: per-account notification preferences and owned alert rules.
    "fluctara.api.v1.notificationscompat:erase_user_data",
    # Protocols compat: owned protocol playback sessions.
    "fluctara.api.v1.protocolscompat:erase_user_data",
    # Reporting compat: owned reports, schedules, and regulatory submissions.
    "fluctara.api.v1.reportingcompat:erase_user_data",
    # Research compat: owned studies, participants, data points, publications, IRBs, profiles.
    "fluctara.api.v1.researchcompat:erase_user_data",
    # Research core compat: owned studies and enrolled participants.
    "fluctara.api.v1.researchcorecompat:erase_user_data",
    # SCPN compat: per-account solver state and live engine instances.
    "fluctara.api.v1.scpncompat:erase_user_data",
    # SDK compat: owned organisations, branding, licences, clinicians, and patients.
    "fluctara.api.v1.sdkcompat:erase_user_data",
    # Spatial compat: owned visual scenes and scene-owner mappings.
    "fluctara.api.v1.spatialcompat:erase_user_data",
    # SSGF compat: per-account field state.
    "fluctara.api.v1.ssgfcompat:erase_user_data",
    # Cloud sync route: in-memory backups, shared protocols, and per-account ratings.
    "fluctara.api.v1.sync:erase_user_data",
    # Temporal route: per-account analysers, unflushed samples and flush counters.
    "fluctara.api.v1.temporal:erase_user_data",
    # Tenant compat: owned tenants, branding, members, settings, domains, audit entries.
    "fluctara.api.v1.tenantcompat:erase_user_data",
    # VIBRANA entrainment compat: remaining per-account sync settings state.
    "fluctara.api.v1.vibranaentrainmentcompat:erase_user_data",
    # WebXR compat: owned sessions, hosted rooms, and room memberships.
    "fluctara.api.v1.webxrcompat:erase_user_data",
    # Wellness AI compat: per-account wellness records.
    "fluctara.api.v1.wellnessaicompat.state:erase_user_data",
    # XR compat: owned sessions, hosted rooms, and room memberships.
    "fluctara.api.v1.xrcompat:erase_user_data",
    # Research export compat service: per-account consent, audit, and pseudonym map instance.
    "fluctara.clinicalvalidation.research_export_compat:erase_user_data",
    # Adaptive compat service: per-account profiles, session history, and optimisers.
    "fluctara.intelligence.adaptive_compat:erase_user_data",
    # Clinical protocols compat service: per-account GENUS consistency trackers.
    "fluctara.protocols.clinical_protocols_compat:erase_user_data",
    "fluctara.sacredgeometry.accounts:erase_user_data",
    # Voice AI compat service: per-account digital-twin profiles and in-memory twin states.
    "fluctara.voiceai.compat:erase_user_data",
    "fluctara.ws.breath_pacer:erase_user_data",
    # Clear local socket centre state independently of the shared database inbox.
    "fluctara.ws.notifications:erase_user_data",
)
"""Registered process-local account erasers, as ``"module:function"``."""

COMPAT_MEMORY_EXCLUSIONS: MappingProxyType[str, str] = MappingProxyType(
    {
        "fluctara.api.v1.coachcompat.models": (
            "Pydantic models and type aliases only; holds no runtime state."
        ),
        "fluctara.api.v1.effectiveness_compat": (
            "All per-account state (_user_baselines, _session_scores, _user_sessions) "
            "is erased by CMP-BIOMETRIC (forget_effectiveness); excluded to avoid double-counting."
        ),
        "fluctara.api.v1.globalcompat": (
            "Tenant-global operator regional and compliance configuration only; "
            "holds no per-account personal data."
        ),
        "fluctara.closedloop.compat": (
            "Biometric closed-loop orchestrators erased by CMP-BIOMETRIC (forget_closed_loop)."
        ),
        "fluctara.devices.wearables_compat": (
            "Handled by CMP-DEVICE (DeviceRightsAdapter) and CMP-BIOMETRIC "
            "(forget_wearable_readings)."
        ),
        "fluctara.expansion.clinical_expansion_compat": (
            "Stateless audio service; stores only _sample_rate."
        ),
        "fluctara.immersive.compat": ("Stateless audio service; stores only _sample_rate."),
        "fluctara.intelligence.adaptive_session_compat": (
            "Biometric sessions erased by CMP-BIOMETRIC (forget_adaptive_sessions) "
            "and durable rows by CMP-GENERIC."
        ),
        "fluctara.intelligence.arsis_closedloop_compat": (
            "Biometric closed-loop bridge erased by CMP-BIOMETRIC (forget_arsis_closed_loop)."
        ),
        "fluctara.intelligence.continuous_monitor_compat": (
            "Biometric monitor state erased by CMP-BIOMETRIC (forget_monitor_readings)."
        ),
        "fluctara.protocols.breath_pacer_compat": (
            "Biometric breath-pacer state erased by CMP-BIOMETRIC "
            "(forget_heart_derived_resonance, forget_session_hrv) and durable rows by CMP-GENERIC."
        ),
        "fluctara.sleep.advanced_sleep_compat": (
            "Stateless sleep service; holds only static chronotype reference data and _sample_rate."
        ),
        "fluctara.ws.compat": (
            "Biometric compatibility socket buffers erased by CMP-BIOMETRIC "
            "(forget_compat_readings)."
        ),
    }
)
"""Explicitly classified compatibility modules excluded from :data:`COMPAT_MEMORY_ERASERS`."""


def resolve_compat_eraser(entry: str) -> CompatMemoryEraser:
    """Import and validate the eraser named ``"module:function"``."""
    module_name, _, function_name = entry.partition(":")
    if not module_name or not function_name:
        raise ValueError(f"compat eraser must be 'module:function', got {entry!r}")
    function = getattr(import_module(module_name), function_name)
    if not callable(function):
        raise TypeError(f"{entry} is not callable")
    return cast(CompatMemoryEraser, function)


def erase_compat_memory_data(user_id: str) -> dict[str, int]:
    """Erase ``user_id`` from every loaded process-memory compatibility store.

    Modules absent from :data:`sys.modules` are skipped with ``0`` without
    importing them, because an unimported pure process-memory module holds no
    per-account records in the serving process.

    If one eraser raises, every remaining loaded eraser is still invoked so a
    single failing store cannot leave personal data behind in later stores on
    repeated retries; a single :class:`RuntimeError` naming only the count and
    module names of the failing stores is raised after the sweep.
    """
    counts: dict[str, int] = {}
    failures: list[tuple[str, Exception]] = []
    for entry in COMPAT_MEMORY_ERASERS:
        module_name, _, function_name = entry.partition(":")
        if not module_name or not function_name:
            raise ValueError(f"compat eraser must be 'module:function', got {entry!r}")
        module = sys.modules.get(module_name)
        if module is None:
            counts[entry] = 0
            continue
        function = getattr(module, function_name)
        if not callable(function):
            raise TypeError(f"{entry} is not callable")
        try:
            counts[entry] = int(cast(CompatMemoryEraser, function)(user_id))
        except Exception as exc:
            failures.append((module_name, exc))
    if failures:
        failed_modules = ", ".join(name for name, _ in failures)
        raise RuntimeError(
            f"compat memory erasure failed in {len(failures)} module(s): {failed_modules}"
        ) from failures[0][1]
    return counts


__all__ = [
    "COMPAT_MEMORY_ERASERS",
    "COMPAT_MEMORY_EXCLUSIONS",
    "CompatMemoryEraser",
    "erase_compat_memory_data",
    "resolve_compat_eraser",
]
