# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — API Surface Ledger Tests
"""Calibrate the ledger's consumption parsing, route flattening and path matching."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi import APIRouter, FastAPI, WebSocket
from starlette.routing import Host, Mount, Router

from fluctara.api.v1.surface_ledger import (
    APP_CONSUMPTION_PATH,
    ConsumedOperation,
    ProductArea,
    RegistrationRecord,
    RouteOperation,
    ServerRouteRecord,
    SurfaceConsumer,
    SurfaceDisposition,
    disposition_counts,
    is_included_router,
    load_app_consumption,
    load_website_consumption,
    parse_consumption_snapshot,
    paths_can_coincide,
    reached_operations,
    reaches,
    registration_findings,
    router_operations,
    server_route_findings,
    shadowed_operations,
    unreached_consumption,
    validate_records,
    website_operations,
)


def _snapshot(operations: Any) -> str:
    return json.dumps({"schema": 1, "operations": operations})


def test_snapshot_parsing_accepts_the_contract() -> None:
    """Read methods and paths, including the unknown-part and WebSocket forms."""

    text = _snapshot(
        [
            {"method": "GET", "path": "/api/v1/a/{}", "sources": ["src/a.ts"]},
            {"method": "ANY", "path": "/api/v1/b{}"},
            {"method": "WS", "path": "/ws/c"},
        ]
    )
    assert parse_consumption_snapshot(text) == (
        ConsumedOperation("GET", "/api/v1/a/{}"),
        ConsumedOperation("ANY", "/api/v1/b{}"),
        ConsumedOperation("WS", "/ws/c"),
    )


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("[]", "schema 1 object"),
        (json.dumps({"schema": 2, "operations": []}), "schema 1 object"),
        (json.dumps({"schema": 1}), "no operations list"),
        (_snapshot(["GET /api/v1/a"]), "must be an object"),
        (_snapshot([{"method": "FETCH", "path": "/api/v1/a"}]), "unknown method"),
        (_snapshot([{"method": "GET", "path": "/health"}]), "outside the API"),
        (_snapshot([{"method": "GET", "path": 7}]), "outside the API"),
    ],
)
def test_snapshot_parsing_rejects_anything_else(text: str, message: str) -> None:
    """Fail loudly on a snapshot the extraction could not have written."""

    with pytest.raises(ValueError, match=message):
        parse_consumption_snapshot(text)


def test_committed_app_snapshot_is_readable(tmp_path: Path) -> None:
    """Load the committed copy and any other path with the same parser."""

    assert load_app_consumption() == parse_consumption_snapshot(APP_CONSUMPTION_PATH.read_text())
    copy = tmp_path / "copy.json"
    copy.write_text(_snapshot([{"method": "POST", "path": "/api/v1/x"}]))
    assert load_app_consumption(copy) == (ConsumedOperation("POST", "/api/v1/x"),)


def test_website_operations_come_from_forms_and_links() -> None:
    """Record API form actions with their method and API links as GET, nothing else."""

    html = """
      <form class="purchase" action="https://api.fluctara.com/api/v1/buy?x=1" method="post">
      <form action='https://api.fluctara.com/api/v1/search'>
      <form action="https://example.test/api/v1/elsewhere" method="post">
      <form class="no-action">
      <a href="https://api.fluctara.com/api/v1/recover#top">Recover</a>
      <a href="https://api.fluctara.com/health">Health</a>
      <a href="/api/v1/relative">Relative</a>
      <link href="https://api.fluctara.com/ws/live">
    """
    assert website_operations(html) == (
        ConsumedOperation("POST", "/api/v1/buy"),
        ConsumedOperation("GET", "/api/v1/recover"),
        ConsumedOperation("GET", "/api/v1/search"),
        ConsumedOperation("GET", "/ws/live"),
    )


def test_website_consumption_reads_every_page(tmp_path: Path) -> None:
    """Merge operations from nested pages and ignore other files."""

    (tmp_path / "a").mkdir()
    (tmp_path / "index.html").write_text('<a href="https://api.fluctara.com/api/v1/one">1</a>')
    (tmp_path / "a" / "index.html").write_text(
        '<a href="https://api.fluctara.com/api/v1/one">1</a>'
        '<form action="https://api.fluctara.com/api/v1/two" method="POST">'
    )
    (tmp_path / "notes.txt").write_text("https://api.fluctara.com/api/v1/three")
    assert load_website_consumption(tmp_path) == (
        ConsumedOperation("GET", "/api/v1/one"),
        ConsumedOperation("POST", "/api/v1/two"),
    )


def _nested_application() -> tuple[FastAPI, APIRouter]:
    outer = APIRouter(prefix="/api/v1/outer")
    middle = APIRouter(prefix="/middle")
    inner = APIRouter(prefix="/inner")

    @inner.get("/leaf")
    def leaf() -> int:
        """Answer the innermost route."""

        return 1

    @middle.post("/item")
    def item() -> int:
        """Answer the middle route."""

        return 2

    @middle.websocket("/live")
    async def live(websocket: WebSocket) -> None:
        """Close the middle WebSocket."""

        await websocket.close()

    @outer.delete("/own/{item_id}")
    def own(item_id: str) -> str:
        """Answer the outer route."""

        return item_id

    middle.include_router(inner, prefix="/deep")
    outer.include_router(middle, prefix="/include")
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
    app.include_router(outer, prefix="/top")
    app.mount("/files", Router())
    return app, outer


def test_router_operations_compose_prefixes_like_the_router() -> None:
    """Flatten nested includes, WebSockets and mounts to the paths the server serves."""

    app, outer = _nested_application()
    assert router_operations(outer) == (
        RouteOperation("GET", "/api/v1/outer/include/middle/deep/inner/leaf"),
        RouteOperation("POST", "/api/v1/outer/include/middle/item"),
        RouteOperation("WS", "/api/v1/outer/include/middle/live"),
        RouteOperation("DELETE", "/api/v1/outer/own/{item_id}"),
    )
    assert router_operations(app.router) == (
        RouteOperation("ANY", "/files/{path:path}"),
        RouteOperation("GET", "/top/api/v1/outer/include/middle/deep/inner/leaf"),
        RouteOperation("POST", "/top/api/v1/outer/include/middle/item"),
        RouteOperation("WS", "/top/api/v1/outer/include/middle/live"),
        RouteOperation("DELETE", "/top/api/v1/outer/own/{item_id}"),
    )
    assert is_included_router(app.router.routes[-2])
    assert not is_included_router(Mount("/files", Router()))


def test_router_operations_reject_unknown_route_kinds() -> None:
    """Refuse to account for a route kind the ledger does not understand."""

    router = Router(routes=[Host("example.test", Router())])
    with pytest.raises(TypeError, match="unsupported route type: Host"):
        router_operations(router)


def test_shadowed_operations_name_every_owner() -> None:
    """Report operations mounted by more than one registration."""

    shared = RouteOperation("GET", "/api/v1/shared")
    registered = {
        ("m.a", "router"): (shared, RouteOperation("GET", "/api/v1/a")),
        ("m.b", "router"): (shared, shared),
    }
    assert shadowed_operations(registered) == {shared: (("m.a", "router"), ("m.b", "router"))}


@pytest.mark.parametrize(
    ("consumed", "route", "expected"),
    [
        ("/api/v1/items", "/api/v1/items", True),
        ("/api/v1/items", "/api/v1/other", False),
        ("/api/v1/items/{}", "/api/v1/items/{item_id}", True),
        ("/api/v1/items/{}/history", "/api/v1/items/{item_id}/history", True),
        ("/api/v1/items/{}/history", "/api/v1/items/{item_id}", False),
        ("/api/v1/items/{}history", "/api/v1/items/{item_id}", True),
        ("/api/v1/items/x/history", "/api/v1/items/{item_id}", False),
        ("/api/v1/items/", "/api/v1/items/{item_id}", False),
        ("/api/v1/items{}", "/api/v1/items", True),
        ("/api/v1/items{}", "/api/v1/items/{item_id}/deep", True),
        ("/api/v1/files/a/b", "/api/v1/files/{name:path}", True),
        ("/api/v1/files/", "/api/v1/files/{name:path}", False),
        ("/api/v1/{}{}", "/api/v1/{kind}/{key}", True),
        ("/api/v1/audio/{}", "/api/v1/audiox", False),
        ("/ws/live", "/ws/live", True),
    ],
)
def test_path_patterns_coincide_only_when_a_real_path_matches_both(
    consumed: str, route: str, expected: bool
) -> None:
    """Treat ``{}`` as any characters and route parameters as their real matchers."""

    assert paths_can_coincide(consumed, route) is expected


def test_reaching_respects_methods_mounts_and_trailing_slashes() -> None:
    """Match the method (or ANY), a mount, and redirect-equivalent trailing slashes."""

    route = RouteOperation("GET", "/api/v1/presets/")
    assert reaches(ConsumedOperation("GET", "/api/v1/presets"), route)
    assert reaches(ConsumedOperation("ANY", "/api/v1/presets/"), route)
    assert not reaches(ConsumedOperation("POST", "/api/v1/presets/"), route)
    assert reaches(
        ConsumedOperation("GET", "/api/v1/plain/"), RouteOperation("GET", "/api/v1/plain")
    )
    assert reaches(ConsumedOperation("WS", "/ws/live"), RouteOperation("WS", "/ws/live"))
    assert reaches(
        ConsumedOperation("POST", "/static/x"), RouteOperation("ANY", "/static/{path:path}")
    )
    assert reaches(ConsumedOperation("GET", "/"), RouteOperation("GET", "/"))


def test_reached_operations_and_unreached_consumption() -> None:
    """Map each consumed operation to its routes and list the ones nothing serves."""

    routes = (
        RouteOperation("POST", "/api/v1/audio/binaural"),
        RouteOperation("POST", "/api/v1/audio/binaural/chaos"),
        RouteOperation("GET", "/api/v1/audiox"),
        RouteOperation("GET", "/api/v1/claims/{claim_id}/history"),
    )
    broad = ConsumedOperation("ANY", "/api/v1/audio/{}")
    claim = ConsumedOperation("GET", "/api/v1/claims/{}/history")
    missing = ConsumedOperation("GET", "/api/v1/nowhere")
    reached = reached_operations((broad, claim, missing), routes)
    assert reached == {
        broad: frozenset(routes[:2]),
        claim: frozenset({routes[3]}),
        missing: frozenset(),
    }
    assert unreached_consumption(reached) == (missing,)


def _registration(
    disposition: SurfaceDisposition = SurfaceDisposition.TRIAGE_PENDING,
    consumers: frozenset[SurfaceConsumer] = frozenset(),
    reason: str = "",
    module: str = "fluctara.api.v1.example",
) -> RegistrationRecord:
    return RegistrationRecord(
        module, "router", ProductArea.PRACTICE, disposition, consumers, reason
    )


def test_record_validation_requires_reasons_consumers_and_unique_keys() -> None:
    """Name each malformed or duplicated record."""

    server = ServerRouteRecord("/health", ProductArea.PLATFORM, SurfaceDisposition.RETIRE)
    findings = validate_records(
        (
            _registration(),
            _registration(),
            _registration(SurfaceDisposition.PORT, module="m.port"),
            _registration(SurfaceDisposition.SERVER_ONLY, reason="probe", module="m.server"),
        ),
        (server, server),
    )
    assert findings == (
        "duplicate registration record: ('fluctara.api.v1.example', 'router')",
        "('m.port', 'router'): port needs a reason",
        "('m.server', 'router'): server_only needs at least one consumer",
        "'/health': retire needs a reason",
        "duplicate server route record: '/health'",
        "'/health': retire needs a reason",
    )
    clean = _registration(
        SurfaceDisposition.SERVER_ONLY, frozenset({SurfaceConsumer.OPERATOR}), "operator routes"
    )
    assert validate_records((clean, _registration(module="m.other")), ()) == ()


def test_registration_findings_bind_records_to_real_use() -> None:
    """Flag missing and stale records, wrong in_app claims and an unnamed website."""

    app_route = RouteOperation("GET", "/api/v1/app")
    site_route = RouteOperation("POST", "/api/v1/site")
    idle_route = RouteOperation("GET", "/api/v1/idle")
    registered = {
        ("m.app", "router"): (app_route,),
        ("m.claims", "router"): (idle_route,),
        ("m.site", "router"): (site_route,),
        ("m.new", "router"): (idle_route,),
    }
    records = {
        ("m.app", "router"): _registration(module="m.app"),
        ("m.claims", "router"): _registration(SurfaceDisposition.IN_APP, module="m.claims"),
        ("m.site", "router"): _registration(module="m.site"),
        ("m.stale", "router"): _registration(module="m.stale"),
    }
    assert registration_findings(records, registered, (app_route,), (site_route,)) == (
        "registration has no ledger record: ('m.new', 'router')",
        "ledger record names no registration: ('m.stale', 'router')",
        "('m.app', 'router'): the app reaches it but the record says triage_pending",
        "('m.claims', 'router'): recorded in_app but the app reaches none of its operations",
        "('m.site', 'router'): the website reaches it but the record does not name the website",
    )
    fixed = {
        ("m.app", "router"): _registration(SurfaceDisposition.IN_APP, module="m.app"),
        ("m.site", "router"): _registration(
            SurfaceDisposition.SERVER_ONLY,
            frozenset({SurfaceConsumer.WEBSITE}),
            "website checkout",
            module="m.site",
        ),
    }
    subset = {key: registered[key] for key in fixed}
    assert registration_findings(fixed, subset, (app_route,), (site_route,)) == ()


def test_disposition_counts_cover_every_disposition() -> None:
    """Count records per disposition, reporting zero for unused ones."""

    counts = disposition_counts((_registration(), _registration(SurfaceDisposition.IN_APP)))
    assert counts["triage_pending"] == 1
    assert counts["in_app"] == 1
    assert set(counts) == {disposition.value for disposition in SurfaceDisposition}
    assert sum(counts.values()) == 2


def test_server_route_findings_require_records_and_mounted_routes() -> None:
    """Flag an unrecorded server route and a recorded one that is not mounted."""

    records = (
        ServerRouteRecord("/health", ProductArea.PLATFORM, SurfaceDisposition.TRIAGE_PENDING),
        ServerRouteRecord("/gone", ProductArea.PLATFORM, SurfaceDisposition.TRIAGE_PENDING),
        ServerRouteRecord(
            "/metrics", ProductArea.PLATFORM, SurfaceDisposition.TRIAGE_PENDING, conditional=True
        ),
    )
    operations = (RouteOperation("GET", "/health"), RouteOperation("GET", "/extra"))
    assert server_route_findings(records, operations) == (
        "server route has no ledger record: '/extra'",
        "ledger server route is not mounted: '/gone'",
    )
