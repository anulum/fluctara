# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Frontend Endpoint Parity
"""Bind the maintained app consumption snapshot to the real mounted backend routes."""

from __future__ import annotations

from pathlib import Path

from fluctara.api.v1.surface_ledger import (
    ANY_METHOD,
    APP_CONSUMPTION_PATH,
    load_app_consumption,
    reached_operations,
    router_operations,
    unreached_consumption,
)
from fluctara.platform.route_warmup import materialise_included_routers
from fluctara.server import create_app

_FRONTEND_SNAPSHOT = (
    Path(__file__).resolve().parents[2].parent / "fluctara-app" / "config" / "api-consumption.json"
)


def test_current_frontend_paths_have_backend_coverage() -> None:
    """Cover current HTTP/WebSocket consumers and reject stale sibling-app snapshots."""
    if _FRONTEND_SNAPSHOT.exists():
        assert APP_CONSUMPTION_PATH.read_bytes() == _FRONTEND_SNAPSHOT.read_bytes(), (
            "backend app-consumption copy differs from the maintained fluctara-app snapshot"
        )
    frontend_calls = load_app_consumption()
    assert len(frontend_calls) >= 250, "unexpectedly few maintained app operations"
    app = create_app()
    materialise_included_routers(app.routes)
    # A catch-all mount cannot establish that the requested HTTP method or
    # WebSocket upgrade is supported. Keep broad matching in the retirement
    # ledger but require a concrete operation here.
    routes = [route for route in router_operations(app.router) if route.method != ANY_METHOD]
    unknown = [call for call in frontend_calls if call.method == ANY_METHOD]
    assert not unknown, "Review client transport methods before release: " + repr(unknown)
    missing = unreached_consumption(reached_operations(frontend_calls, routes))
    assert not missing, "Missing backend coverage for maintained app calls: " + repr(missing)
