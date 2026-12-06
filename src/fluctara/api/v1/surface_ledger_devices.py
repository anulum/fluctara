# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Devices API registration records
"""Classified devices registrations and their retained consumer contracts.

Disposition records are construction/consumer decisions, not evidence that a
capability is wired, medically validated or deployed. Route order remains in
:mod:`fluctara.api.v1.registry`; unconsumed operations inside IN_APP records
retain their own completion and qualification requirements.
"""

from __future__ import annotations

from fluctara.api.v1.surface_ledger import ProductArea as _A
from fluctara.api.v1.surface_ledger import RegistrationRecord as _R
from fluctara.api.v1.surface_ledger import SurfaceDisposition as _D

DEVICES_REGISTRATION_RECORDS: tuple[_R, ...] = (
    _R(
        "fluctara.api.v1.wearables",
        "router",
        _A.DEVICES,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Bring the wearable/provider catalogue and explicit simulated-data "
            "workflows into Devices with bounded windows and the existing "
            "connection authorities. Physical/provider reads require their "
            "actual access and qualification; simulation is not connection "
            "evidence."
        ),
    ),
    _R(
        "fluctara.api.v1.mobilepwacompat",
        "router",
        _A.DEVICES,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Reconcile manifest, offline metadata, device registration and "
            "quick-session configuration with the app's own PWA/mobile "
            "workflow. Endpoint existence does not establish offline or push "
            "delivery."
        ),
    ),
    _R(
        "fluctara.api.v1.focuscalmcompat",
        "router",
        _A.DEVICES,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Integrate the FocusCalm catalogue requirement and existing "
            "explicit refusals into the Devices workflow. Physical access "
            "remains unavailable until a real protocol/adapter is qualified; "
            "do not replace refusal with a synthetic connection."
        ),
    ),
    _R(
        "fluctara.api.v1.apollocompat",
        "router",
        _A.DEVICES,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Integrate the Apollo reference vibe catalogue and protocol "
            "requirement with the Devices workflow. Reference suggestions do "
            "not start a physical vibe; retain unavailable output until a real "
            "adapter is qualified."
        ),
    ),
    _R(
        "fluctara.api.v1.hardwarev2compat",
        "router",
        _A.DEVICES,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Merge the alias with the same connection store behind "
            "/api/v1/hardwarev2 and Devices. Provider readiness/recovery and "
            "standalone execution stay unavailable until real provider and "
            "output integration is accepted."
        ),
    ),
    _R(
        "fluctara.api.v1.cgmcompat",
        "router",
        _A.DEVICES,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Expose explicit simulated glucose separately from supplied sensor "
            "readings in the metabolic workflow. Complete bounded histories "
            "and source-labelled summaries; physical glucose access and "
            "clinical interpretations need their own qualification."
        ),
    ),
    _R(
        "fluctara.api.v1.devicescompat",
        "router_v1",
        _A.DEVICES,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Consolidate both compatibility catalogue/refusal shapes with "
            "/devices and the canonical /api/v1/devices and capability "
            "contracts. Verify every retained standalone field before "
            "retirement; absent hardware/protocols remain explicit refusals."
        ),
    ),
    _R(
        "fluctara.api.v1.devicescompat",
        "router_v3",
        _A.DEVICES,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Consolidate both compatibility catalogue/refusal shapes with "
            "/devices and the canonical /api/v1/devices and capability "
            "contracts. Verify every retained standalone field before "
            "retirement; absent hardware/protocols remain explicit refusals."
        ),
    ),
    _R(
        "fluctara.api.v1.mobilecompat",
        "router",
        _A.DEVICES,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Merge the compatibility push-token registration with the app's "
            "mobile/account contract. Persisting a token does not establish a "
            "push provider or delivered notification; keep delivery "
            "requirements explicit."
        ),
    ),
    _R(
        "fluctara.api.v1.cgmreportcompat",
        "cgm_report_router",
        _A.DEVICES,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Merge accounted glucose reports from caller-supplied readings "
            "with the canonical metabolic reporting workflow. A supplied or "
            "simulated reading is not a connected sensor, validated diagnosis "
            "or qualified physiological response."
        ),
    ),
    _R(
        "fluctara.api.v1.eeg",
        "router",
        _A.DEVICES,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Bring the caller-owned explicit simulated EEG "
            "connection/recording flow into Devices/EVS. Keep synthetic powers "
            "and physical protocol requirements visible; a simulated session "
            "is not a qualified EEG acquisition."
        ),
    ),
    _R(
        "fluctara.api.v1.capabilities",
        "router",
        _A.DEVICES,
        _D.IN_APP,
    ),
    _R(
        "fluctara.api.v1.devices",
        "router",
        _A.DEVICES,
        _D.IN_APP,
    ),
    _R(
        "fluctara.api.v1.body_profiles",
        "router",
        _A.DEVICES,
        _D.IN_APP,
    ),
    _R(
        "fluctara.api.v1.context_profiles",
        "router",
        _A.DEVICES,
        _D.IN_APP,
    ),
    _R(
        "fluctara.api.v1.ans",
        "router",
        _A.DEVICES,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Bring the declared ANS protocol/session/breathing rules into "
            "source-labelled practice controls. Finish actual "
            "output/adaptation wiring and observation provenance; protocol "
            "names and supplied HRV do not establish autonomic state or "
            "response."
        ),
    ),
    _R(
        "fluctara.api.v1.hrvextras",
        "router",
        _A.DEVICES,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Bring supplied HRV/geomagnetic observation comparison into "
            "Insight with explicit sources and time alignment. Correlation is "
            "not a scan, detected cause or qualified stimulus adjustment; "
            "absent paired readings remain unavailable."
        ),
    ),
    _R(
        "fluctara.api.v1.cgmreports",
        "cgm_router",
        _A.DEVICES,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Bring caller-reading summaries, hourly profiles, CSV export and "
            "explicit demos into one metabolic view. Retain missing-connector "
            "refusals, supplied/simulated provenance and clinical "
            "qualification; a report does not prove a sensor connection."
        ),
    ),
    _R(
        "fluctara.api.v1.hardwarev2",
        "router",
        _A.DEVICES,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Bring the persisted "
            "provider/connection/complication/standalone-session contract into "
            "Devices. Keep current provider/protocol refusals until actual "
            "credentials and hardware/output qualification are supplied; saved "
            "metadata is not a connection."
        ),
    ),
    _R(
        "fluctara.api.v1.mobile",
        "router",
        _A.DEVICES,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Bring persisted device registrations, offline sync queues and "
            "declared health-provider handshakes into the mobile/app workflow. "
            "Finish actual SDK/provider/push delivery; saved authorisation and "
            "queue metadata do not establish synchronisation."
        ),
    ),
    _R(
        "fluctara.api.v1.fnirs",
        "router",
        _A.DEVICES,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Bring caller fNIRS device/recording/training records and "
            "supplied-signal calculators into qualified Devices/Insight views. "
            "Preserve signal source and absent acquisition/output; catalogues "
            "and calculations are not a connected optical device."
        ),
    ),
    _R(
        "fluctara.api.v1.optical",
        "router",
        _A.DEVICES,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Bring non-invasive optical CW/TD-fNIRS and HD-DOT MBLL, SNIRF "
            "v1.1, and BIDS-NIRS v1.9.0 export workflows into qualified "
            "Devices/Research views. Keep hardware profiles marked unqualified "
            "until real bench qualification passes."
        ),
    ),
    _R(
        "fluctara.api.v1.sync",
        "router",
        _A.DEVICES,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Bring backup/restore and shared-protocol rating into the "
            "account/library workflow on canonical stores. Complete real "
            "bounded durable restoration and account ownership; a backup "
            "descriptor or shared entry is not a cloud transfer."
        ),
    ),
    _R(
        "fluctara.api.v1.atlas",
        "router",
        _A.DEVICES,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Bring the traditional body-reference catalogue into the "
            "appropriate reference view with explicit traditional/editorial "
            "basis. This BodyAtlas is distinct from the paused Holonomic Atlas "
            "prototype; catalogue mappings are not measured anatomy or "
            "stimulation effects."
        ),
    ),
    _R(
        "fluctara.api.v1.bodyatlas",
        "router",
        _A.DEVICES,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Converge the duplicate body-reference path with /api/v1/atlas "
            "while preserving traditional provenance and all fields. It is "
            "BodyAtlas reference data, not the paused Holonomic Atlas "
            "integration or a qualified targeting method."
        ),
    ),
    _R("fluctara.ws.devices", "router", _A.DEVICES, _D.IN_APP),
)
"""Complete devices registration classification."""
