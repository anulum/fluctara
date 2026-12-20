# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Route Warm-Up
"""Tests for the eager included-router materialisation and its lifespan wiring.

FastAPI 0.139's lazy ``_IncludedRouter`` proxies build their effective route
tables on the first matching request; the warm-up forces that build during
lifespan startup so a bound socket means "ready to serve".
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

import anyio
import pytest
from fastapi import APIRouter, FastAPI
from fastapi.routing import _IncludedRouter

from fluctara.platform.route_warmup import materialise_included_routers
from fluctara.server import _compose_lifespan


def _nested_app() -> FastAPI:
    inner = APIRouter()

    @inner.get("/leaf")
    def leaf() -> dict[str, Any]:
        return {"ok": True}

    outer = APIRouter()

    @outer.get("/mid")
    def mid() -> dict[str, Any]:
        return {"ok": True}

    outer.include_router(inner, prefix="/inner")
    app = FastAPI()
    app.include_router(outer, prefix="/outer")
    return app


class TestMaterialiseIncludedRouters:
    def test_touches_nested_proxies(self) -> None:
        app = _nested_app()
        count = materialise_included_routers(app.routes)
        # Lazy FastAPI: outer + nested inner proxy. Eager (older) FastAPI
        # flattens at include time and the walk is an honest no-op.
        lazy = any(hasattr(r, "effective_candidates") for r in app.routes)
        assert count == (2 if lazy else 0)

    def test_idempotent_and_serves_after_warmup(self) -> None:
        from fastapi.testclient import TestClient

        app = _nested_app()
        first = materialise_included_routers(app.routes)
        assert materialise_included_routers(app.routes) == first  # cached, stable
        client = TestClient(app)
        assert client.get("/outer/mid").status_code == 200
        assert client.get("/outer/inner/leaf").status_code == 200

    def test_plain_routes_are_no_op(self) -> None:
        app = FastAPI()

        @app.get("/direct")
        def direct() -> dict[str, Any]:
            return {"ok": True}

        # Direct decorator routes are concrete, never proxied.
        direct_routes = [r for r in app.routes if getattr(r, "path", "") == "/direct"]
        assert materialise_included_routers(direct_routes) == 0

    def test_empty_iterable(self) -> None:
        assert materialise_included_routers([]) == 0


class TestComposedLifespan:
    def test_without_redis_warms_routes(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Startup materialises the actual nested proxies before serving either routed endpoint."""
        from fastapi.testclient import TestClient

        app = _nested_app()
        expected = 2 if any(hasattr(route, "effective_candidates") for route in app.routes) else 0
        warmed: list[int] = []

        def observe(routes: Iterable[Any]) -> int:
            """Forward the real materialisation and retain its actual count."""
            count = materialise_included_routers(routes)
            warmed.append(count)
            return count

        monkeypatch.setattr("fluctara.server.materialise_included_routers", observe)
        lifespan = _compose_lifespan(None)

        async def run() -> None:
            """Observe the real route materialisation before the lifespan yields."""
            async with lifespan(app):
                assert warmed == [expected]

        anyio.run(run)
        client = TestClient(app)
        assert client.get("/outer/mid").json() == {"ok": True}
        assert client.get("/outer/inner/leaf").json() == {"ok": True}
        # After startup every proxy is materialised: a fresh walk still
        # reports the same count instantly (version-cached, no rebuild).
        for route in app.routes:
            if hasattr(route, "effective_candidates"):
                assert isinstance(route, _IncludedRouter)
                assert route._effective_candidates_version is not None

    def test_with_redis_runs_backplane_lifespan(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import fluctara.ws.backplane as backplane

        events: list[str] = []

        def fake_make_lifespan(url: str) -> Any:
            from contextlib import asynccontextmanager

            @asynccontextmanager
            async def _ls(_app: Any) -> Any:
                events.append(f"start:{url}")
                yield
                events.append("stop")

            return _ls

        monkeypatch.setattr(backplane, "make_lifespan", fake_make_lifespan)
        app = _nested_app()
        lifespan = _compose_lifespan("redis://example.invalid:6379/0")

        async def run() -> None:
            async with lifespan(app):
                events.append("body")

        anyio.run(run)
        assert events == ["start:redis://example.invalid:6379/0", "body", "stop"]
        for route in app.routes:
            if hasattr(route, "effective_candidates"):
                assert isinstance(route, _IncludedRouter)
                assert route._effective_candidates_version is not None


def test_cold_probes_do_not_build_the_application_route_tables() -> None:
    """Serve every probe without compiling unrelated routers on the request path."""
    from fastapi.testclient import TestClient

    from fluctara.server import create_app

    app = create_app()
    # Deliberately omit lifespan here. The startup tests above cover the eager walk.
    client = TestClient(app)
    try:
        assert client.get("/health").json()["api"] == "ok"
        assert client.get("/live").json() == {"status": "ok"}
        assert client.get("/ready").json()["workers"] == "unavailable"
        built = [
            route
            for route in app.routes
            if isinstance(route, _IncludedRouter)
            and route._effective_candidates_version is not None
        ]
        assert len(built) == 1, "only the shared probe router should need materialisation"
    finally:
        client.close()
