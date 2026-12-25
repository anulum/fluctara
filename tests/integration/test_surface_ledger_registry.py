# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — API Surface Ledger Registry Tests
"""Bind the surface ledger to the real application, app snapshot and website."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from fastapi import FastAPI

from fluctara.api.v1.registry import ROUTERS, WS_ROUTERS
from fluctara.api.v1.surface_ledger import (
    ConsumedOperation,
    ProductArea,
    RegistrationRecord,
    RouteOperation,
    SurfaceDisposition,
    disposition_counts,
    load_app_consumption,
    load_website_consumption,
    reached_operations,
    registration_findings,
    router_operations,
    server_route_findings,
    shadowed_operations,
    unreached_consumption,
    validate_records,
)
from fluctara.api.v1.surface_ledger_records import (
    REGISTRATION_RECORDS,
    SERVER_ROUTE_RECORDS,
    TRIAGE_PENDING_CEILING,
)
from fluctara.platform.route_warmup import materialise_included_routers
from fluctara.server import create_app

_SITE = Path(__file__).parents[2] / "docs" / "site"


@dataclass(frozen=True)
class _Surface:
    """The mounted surface of one application instance and what its clients reach."""

    app: FastAPI
    registered: dict[tuple[str, str], tuple[RouteOperation, ...]]
    mounted: tuple[RouteOperation, ...]
    app_reached: frozenset[RouteOperation]
    website_reached: frozenset[RouteOperation]


def _reached(
    consumed: tuple[ConsumedOperation, ...], mounted: tuple[RouteOperation, ...]
) -> frozenset[RouteOperation]:
    return frozenset(
        route for routes in reached_operations(consumed, mounted).values() for route in routes
    )


@pytest.fixture(scope="module")
def surface(tmp_path_factory: pytest.TempPathFactory) -> Iterator[_Surface]:
    """Build the real application with every lazy router materialised."""

    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("FLUCTARA_DB_PATH", str(tmp_path_factory.mktemp("ledger") / "app.db"))
        app = create_app()
        materialise_included_routers(app.routes)
        registered = {
            (registration._module, registration._attr): router_operations(registration.load())
            for registration in (*ROUTERS, *WS_ROUTERS)
        }
        mounted = router_operations(app.router)
        yield _Surface(
            app,
            registered,
            mounted,
            _reached(load_app_consumption(), mounted),
            _reached(load_website_consumption(_SITE), mounted),
        )


def _server_level(surface: _Surface) -> tuple[RouteOperation, ...]:
    registered = {
        operation for operations in surface.registered.values() for operation in operations
    }
    return tuple(operation for operation in surface.mounted if operation not in registered)


def _records() -> dict[tuple[str, str], RegistrationRecord]:
    return {record.selector: record for record in REGISTRATION_RECORDS}


def test_records_are_well_formed() -> None:
    """Every record is unique and explains every decision it states."""

    assert validate_records(REGISTRATION_RECORDS, SERVER_ROUTE_RECORDS) == ()


def test_every_app_request_reaches_a_mounted_route(surface: _Surface) -> None:
    """An app call to a route the server does not mount fails the ledger."""

    reached = reached_operations(load_app_consumption(), surface.mounted)
    assert unreached_consumption(reached) == ()


def test_single_neuron_workspace_consumes_all_real_model_operations(surface: _Surface) -> None:
    """Bind the retained model's app ownership to all six mounted client operations."""
    record = next(
        item for item in REGISTRATION_RECORDS if item.selector == ("fluctara.api.v1.lif", "router")
    )
    expected = frozenset(
        (
            RouteOperation("POST", "/api/v1/lif/simulate-entrainment"),
            RouteOperation("GET", "/api/v1/lif/frequency-response"),
            RouteOperation("GET", "/api/v1/lif/brainwave-entrainment"),
            RouteOperation("GET", "/api/v1/lif/workspace"),
            RouteOperation("PUT", "/api/v1/lif/workspace"),
            RouteOperation("DELETE", "/api/v1/lif/workspace"),
        )
    )
    assert record.disposition == SurfaceDisposition.IN_APP
    assert frozenset(surface.registered[record.selector]) == expected
    assert expected <= surface.app_reached


def test_calibration_page_consumes_the_passport_custody_operations(surface: _Surface) -> None:
    """Bind the /calibration page to read, save and delete; EEG upload stays a server path."""
    record = _records()[("fluctara.api.v1.calibration_passport", "router")]
    custody = frozenset(
        (
            RouteOperation("GET", "/api/v1/calibration/passport"),
            RouteOperation("POST", "/api/v1/calibration/passport"),
            RouteOperation("DELETE", "/api/v1/calibration/passport"),
        )
    )
    eeg = RouteOperation("POST", "/api/v1/calibration/passport/iaf-from-eeg")
    assert record.disposition == SurfaceDisposition.IN_APP
    assert frozenset(surface.registered[record.selector]) == custody | {eeg}
    assert custody <= surface.app_reached
    assert eeg not in surface.app_reached


def test_calibration_page_runs_the_breath_pacer_resonance_sweep(surface: _Surface) -> None:
    """Bind the /calibration resonance test to the sweep's start, state and interval routes."""
    record = _records()[("fluctara.api.v1.breathpacer", "router")]
    sweep = frozenset(
        (
            RouteOperation("POST", "/api/v2/breath-pacer/resonance/test/start"),
            RouteOperation("GET", "/api/v2/breath-pacer/resonance/test/{test_id}"),
            RouteOperation("POST", "/api/v2/breath-pacer/resonance/test/{test_id}/hrv"),
        )
    )
    assert record.disposition == SurfaceDisposition.IN_APP
    assert sweep <= frozenset(surface.registered[record.selector])
    assert sweep <= surface.app_reached


def test_ambient_and_functional_carrier_routes_are_reached_by_app(surface: _Surface) -> None:
    """Bind the ambient controls and functional carrier workbench to their mounted routes."""
    ambient_record = _records()[("fluctara.api.v1.ambient", "router")]
    audio_record = _records()[("fluctara.api.v1.audio", "router")]
    functional = frozenset(
        (
            RouteOperation("POST", "/api/v1/audio/ambient/chunks"),
            RouteOperation("GET", "/api/v1/audio/functional-carriers/catalogue"),
            RouteOperation("POST", "/api/v1/audio/functional-carriers/dose"),
            RouteOperation("POST", "/api/v1/audio/functional-carriers/render"),
        )
    )
    library = RouteOperation("GET", "/api/v1/audio/soundscape-library")
    assert ambient_record.disposition == audio_record.disposition == SurfaceDisposition.IN_APP
    assert functional == frozenset(surface.registered[ambient_record.selector])
    assert library in frozenset(surface.registered[audio_record.selector])
    assert functional <= surface.app_reached
    assert library in surface.app_reached


def test_app_reaches_reference_anatomy_without_claiming_product_routes(surface: _Surface) -> None:
    """Attribute the JavaScript pack loader to the specific catalogue operation it calls."""
    record = _records()[("fluctara.api.v1.catalogue", "router")]
    anatomy = RouteOperation("GET", "/api/v1/catalogue/anatomy/{pack}")
    assert record.disposition is SurfaceDisposition.IN_APP
    assert surface.app_reached.intersection(surface.registered[record.selector]) == {anatomy}


def test_browser_sensor_bus_reaches_the_device_socket(surface: _Surface) -> None:
    """Bind the app's sensor bus to /ws/devices, the device registration's only socket."""
    record = _records()[("fluctara.ws.devices", "router")]
    socket = RouteOperation("WS", "/ws/devices")
    assert record.disposition == SurfaceDisposition.IN_APP
    assert surface.registered[record.selector] == (socket,)
    assert socket in surface.app_reached


def test_geometry_workbench_consumes_complete_independent_native_operations(
    surface: _Surface,
) -> None:
    """Bind the real app to eight account operations; L16 weights stay a server telemetry route."""
    expected = frozenset(
        (
            RouteOperation("POST", "/api/v1/ssgf/init"),
            RouteOperation("POST", "/api/v1/ssgf/step"),
            RouteOperation("GET", "/api/v1/ssgf/state"),
            RouteOperation("GET", "/api/v1/ssgf/audio"),
            RouteOperation("POST", "/api/v1/ssgf/reset"),
            RouteOperation("GET", "/api/v1/ssgf/workspace"),
            RouteOperation("PUT", "/api/v1/ssgf/workspace"),
            RouteOperation("DELETE", "/api/v1/ssgf/workspace"),
        )
    )
    weights = RouteOperation("GET", "/api/v1/ssgf/weights")
    account = _records()[("fluctara.api.v1.ssgf", "router")]
    connection = _records()[("fluctara.ws.ssgf", "router")]
    assert account.disposition == connection.disposition == SurfaceDisposition.IN_APP
    assert frozenset(surface.registered[account.selector]) == expected | {weights}
    assert expected <= surface.app_reached
    assert weights not in surface.app_reached
    socket = RouteOperation("WS", "/ws/ssgf")
    assert surface.registered[connection.selector] == (socket,)
    assert socket in surface.app_reached


def test_studio_export_workspace_consumes_every_native_export_operation(surface: _Surface) -> None:
    """Bind the maintained export client to all seven real mounted export operations."""
    prefix = "/api/v1/studio/exports"
    expected = frozenset(
        (
            RouteOperation("POST", prefix),
            RouteOperation("GET", prefix),
            RouteOperation("GET", f"{prefix}/capabilities"),
            RouteOperation("GET", f"{prefix}/{{operation_id}}"),
            RouteOperation("POST", f"{prefix}/{{operation_id}}/cancel"),
            RouteOperation("POST", f"{prefix}/{{operation_id}}/download-access"),
            RouteOperation("GET", f"{prefix}/{{operation_id}}/download"),
        )
    )
    record = _records()[("fluctara.api.v1.studio_exports", "router")]
    assert record.disposition == SurfaceDisposition.IN_APP
    assert frozenset(surface.registered[record.selector]) == expected
    assert expected <= surface.app_reached


def test_sleep_journal_consumes_every_recording_operation(surface: _Surface) -> None:
    """Bind the actual journal consumer to the complete native recording registration."""
    expected = frozenset(
        (
            RouteOperation("POST", "/api/v1/sleep/sessions/start"),
            RouteOperation("POST", "/api/v1/sleep/sessions/{session_id}/stage"),
            RouteOperation("POST", "/api/v1/sleep/sessions/{session_id}/stop"),
            RouteOperation("GET", "/api/v1/sleep/sessions/{session_id}"),
            RouteOperation("GET", "/api/v1/sleep/sessions"),
            RouteOperation("POST", "/api/v1/sleep/circadian/profile"),
            RouteOperation("GET", "/api/v1/sleep/circadian"),
            RouteOperation("GET", "/api/v1/sleep/circadian/recommend"),
            RouteOperation("POST", "/api/v1/sleep/dreams/start"),
            RouteOperation("POST", "/api/v1/sleep/dreams/{session_id}/cue"),
            RouteOperation("POST", "/api/v1/sleep/dreams/{session_id}/stop"),
            RouteOperation("GET", "/api/v1/sleep/dreams"),
            RouteOperation("GET", "/api/v1/sleep/stages"),
            RouteOperation("POST", "/api/v1/sleep/audio/render"),
            RouteOperation("GET", "/api/v1/sleep/tmr/plans"),
            RouteOperation("POST", "/api/v1/sleep/tmr/plans"),
            RouteOperation("POST", "/api/v1/sleep/tmr/plans/{plan_id}/evaluate-gate"),
            RouteOperation("POST", "/api/v1/sleep/tmr/plans/{plan_id}/recall"),
            RouteOperation("DELETE", "/api/v1/sleep/tmr/plans/{plan_id}"),
        )
    )
    record = _records()[("fluctara.api.v1.sleep", "router")]
    assert record.disposition == SurfaceDisposition.IN_APP
    assert frozenset(surface.registered[record.selector]) == expected
    assert expected <= surface.app_reached


def test_advanced_sleep_compatibility_keeps_its_unfinished_independent_outcome(
    surface: _Surface,
) -> None:
    """The journal must preserve all nine separately owned compatibility operations."""
    prefix = "/api/v3/advanced-sleep"
    expected = frozenset(
        (
            RouteOperation("GET", f"{prefix}/status"),
            RouteOperation("POST", f"{prefix}/chronotype/assess"),
            RouteOperation("POST", f"{prefix}/chronotype/protocol"),
            RouteOperation("POST", f"{prefix}/induction"),
            RouteOperation("POST", f"{prefix}/dream/rem-enhancement"),
            RouteOperation("POST", f"{prefix}/dream/lucid"),
            RouteOperation("POST", f"{prefix}/polyphasic/power-nap"),
            RouteOperation("POST", f"{prefix}/session"),
            RouteOperation("POST", f"{prefix}/debt/calculate"),
        )
    )
    record = _records()[("fluctara.api.v1.advancedsleepcompat", "router")]
    assert record.disposition == SurfaceDisposition.FINISH_THEN_PORT
    assert frozenset(surface.registered[record.selector]) == expected
    assert expected <= frozenset(surface.mounted)
    assert expected.isdisjoint(surface.app_reached)


def test_every_website_request_reaches_a_mounted_route(surface: _Surface) -> None:
    """The public website's forms and links resolve to mounted routes."""

    website = load_website_consumption(_SITE)
    assert website, "the website sends no server operations; the scan no longer sees them"
    assert unreached_consumption(reached_operations(website, surface.mounted)) == ()
    assert surface.website_reached


def test_registration_records_match_real_use(surface: _Surface) -> None:
    """Each registration has one record and in_app holds exactly where the app reaches it."""

    findings = registration_findings(
        _records(), surface.registered, surface.app_reached, surface.website_reached
    )
    assert findings == ()


def test_an_unrecorded_registration_is_caught(surface: _Surface) -> None:
    """A registration added without a record is reported, proving the gate sees new items."""

    registered = {
        **surface.registered,
        ("fluctara.api.v1.unrecorded", "router"): (RouteOperation("GET", "/api/v1/unrecorded"),),
    }
    findings = registration_findings(
        _records(), registered, surface.app_reached, surface.website_reached
    )
    assert findings == (
        "registration has no ledger record: ('fluctara.api.v1.unrecorded', 'router')",
    )


def test_server_level_routes_are_recorded(surface: _Surface) -> None:
    """Routes mounted outside the registry each have a record, and a new one is caught."""

    server_level = _server_level(surface)
    assert server_route_findings(SERVER_ROUTE_RECORDS, server_level) == ()
    extra = (*server_level, RouteOperation("GET", "/unrecorded"))
    assert server_route_findings(SERVER_ROUTE_RECORDS, extra) == (
        "server route has no ledger record: '/unrecorded'",
    )


def test_no_operation_is_mounted_twice(surface: _Surface) -> None:
    """Two registrations serving one operation would leave one of them unreachable."""

    assert shadowed_operations(surface.registered) == {}


def test_triage_ceiling_is_the_measured_count() -> None:
    """The pending-triage count equals its ceiling, so triage can only lower both."""

    assert disposition_counts(REGISTRATION_RECORDS)["triage_pending"] == TRIAGE_PENDING_CEILING


def test_every_registration_has_a_mounted_classified_surface(surface: _Surface) -> None:
    """Require a decision and real mounted operations across every product area."""
    pending = tuple(
        record.selector
        for record in REGISTRATION_RECORDS
        if record.disposition == SurfaceDisposition.TRIAGE_PENDING
    )
    assert not pending, f"unclassified registrations: {pending}"
    assert {record.area for record in REGISTRATION_RECORDS} == set(ProductArea)
    for record in REGISTRATION_RECORDS:
        assert surface.registered[record.selector]


def test_registration_flattening_matches_the_openapi_contract(surface: _Surface) -> None:
    """Flattened HTTP operations cover the published schema, so no include prefix is lost."""

    schema = surface.app.openapi()["paths"]
    published = {
        RouteOperation(method.upper(), path)
        for path, item in schema.items()
        for method in item
        if method in {"get", "post", "put", "patch", "delete"}
    }
    assert published <= set(surface.mounted)


def test_cymatics_workspace_consumes_all_real_image_and_preference_operations(
    surface: _Surface,
) -> None:
    """Require precise client methods to reach the canonical mounted Cymatics workflow.

    The resonance-card operations are mounted by the same registration, which includes
    ``fluctara.api.v1.cymatics_cards``.
    """
    record = next(
        item
        for item in REGISTRATION_RECORDS
        if item.selector == ("fluctara.api.v1.cymatics", "router")
    )
    expected = frozenset(
        (
            RouteOperation("GET", "/api/v1/cymatics/catalogue"),
            RouteOperation("POST", "/api/v1/cymatics/images"),
            RouteOperation("POST", "/api/v1/cymatics/spectrum"),
            RouteOperation("GET", "/api/v1/cymatics/workspace"),
            RouteOperation("PUT", "/api/v1/cymatics/workspace"),
            RouteOperation("DELETE", "/api/v1/cymatics/workspace"),
            RouteOperation("GET", "/api/v1/cymatics/cards/keys"),
            RouteOperation("POST", "/api/v1/cymatics/cards"),
        )
    )
    consumed = frozenset(
        RouteOperation(item.method, item.path)
        for item in load_app_consumption()
        if item.path.startswith("/api/v1/cymatics/")
    )
    assert record.disposition == SurfaceDisposition.IN_APP
    assert consumed == expected
    assert expected <= frozenset(surface.registered[record.selector])
    assert expected <= surface.app_reached


def test_arsis_workspace_consumes_the_complete_standalone_contract(surface: _Surface) -> None:
    """Bind all nine actual workspace operations without graduating the closed-loop family."""
    record = next(
        item
        for item in REGISTRATION_RECORDS
        if item.selector == ("fluctara.api.v1.arsis", "router")
    )
    standalone = frozenset(
        operation
        for operation in surface.app_reached
        if operation.path.startswith("/api/v1/arsis/")
    )
    assert standalone == frozenset(
        {
            RouteOperation("GET", "/api/v1/arsis/status"),
            RouteOperation("GET", "/api/v1/arsis/goals"),
            RouteOperation("GET", "/api/v1/arsis/protocols"),
            RouteOperation("GET", "/api/v1/arsis/preferences"),
            RouteOperation("POST", "/api/v1/arsis/preferences"),
            RouteOperation("POST", "/api/v1/arsis/recommendations"),
            RouteOperation("POST", "/api/v1/arsis/session/record"),
            RouteOperation("POST", "/api/v1/arsis/effectiveness"),
            RouteOperation("GET", "/api/v1/arsis/user/{path_user_id}/stats"),
        }
    )
    assert record.disposition == SurfaceDisposition.IN_APP
    assert (
        next(
            item
            for item in REGISTRATION_RECORDS
            if item.selector == ("fluctara.api.v1.arsisclosedloop", "router")
        ).disposition
        == SurfaceDisposition.FINISH_THEN_PORT
    )


def test_sacred_geometry_body_atlas_and_coherence_surfaces_in_app(surface: _Surface) -> None:
    """Bind Sacred Geometry, Body Atlas, and Coherence Healing surfaces to in_app."""
    records = _records()
    for selector in (
        ("fluctara.api.v1.vibrana", "router"),
        ("fluctara.ws.vibrana", "router"),
        ("fluctara.api.v1.atlas", "router"),
        ("fluctara.api.v1.lazarus", "router"),
        ("fluctara.ws.lazarus", "router"),
    ):
        assert records[selector].disposition == SurfaceDisposition.IN_APP
    expected_reached = frozenset(
        (
            RouteOperation("GET", "/api/v1/vibrana/modes"),
            RouteOperation("GET", "/api/v1/vibrana/patterns"),
            RouteOperation("GET", "/api/v1/vibrana/state"),
            RouteOperation("POST", "/api/v1/vibrana/configure"),
            RouteOperation("POST", "/api/v1/vibrana/petals/activate"),
            RouteOperation("POST", "/api/v1/vibrana/sync"),
            RouteOperation("POST", "/api/v1/vibrana/audio"),
            RouteOperation("WS", "/ws/vibrana"),
            RouteOperation("GET", "/api/v1/atlas/chakras"),
            RouteOperation("GET", "/api/v1/atlas/meridians"),
            RouteOperation("GET", "/api/v1/vibrana/geometry"),
            RouteOperation("GET", "/api/v1/vibrana/colors/{mode}"),
            RouteOperation("POST", "/api/v1/vibrana/session/start"),
            RouteOperation("POST", "/api/v1/vibrana/session/stop"),
            RouteOperation("GET", "/api/v1/lazarus/targets"),
            RouteOperation("GET", "/api/v1/lazarus/session"),
            RouteOperation("POST", "/api/v1/lazarus/sessions/start"),
            RouteOperation("POST", "/api/v1/lazarus/sessions/update"),
            RouteOperation("POST", "/api/v1/lazarus/sessions/stop"),
            RouteOperation("WS", "/ws/lazarus/{session_id}"),
        )
    )
    assert expected_reached <= surface.app_reached
