# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Response Cache

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.middleware.response_cache import ResponseCacheMiddleware


def _make_app(max_age: int = 0, prefix: str | None = None) -> FastAPI:
    app = FastAPI()
    app.add_middleware(ResponseCacheMiddleware, max_age=max_age, path_prefix=prefix)

    @app.get("/data")
    async def data():
        return {"value": 42}

    @app.post("/submit")
    async def submit():
        return {"ok": True}

    @app.get("/other")
    async def other():
        return {"other": True}

    return app


def test_etag_present():
    client = TestClient(_make_app())
    resp = client.get("/data")
    assert resp.status_code == 200
    assert "ETag" in resp.headers


def test_cache_control_no_cache():
    client = TestClient(_make_app(max_age=0))
    resp = client.get("/data")
    assert "no-cache" in resp.headers.get("Cache-Control", "")


def test_cache_control_max_age():
    client = TestClient(_make_app(max_age=300))
    resp = client.get("/data")
    assert "max-age=300" in resp.headers.get("Cache-Control", "")


def test_post_not_cached():
    client = TestClient(_make_app())
    resp = client.post("/submit")
    assert "ETag" not in resp.headers


def test_prefix_filter():
    client = TestClient(_make_app(prefix="/data"))
    resp = client.get("/other")
    assert "ETag" not in resp.headers
    resp2 = client.get("/data")
    assert "ETag" in resp2.headers


def test_304_on_matching_etag():
    client = TestClient(_make_app())
    resp1 = client.get("/data")
    etag = resp1.headers["ETag"]
    resp2 = client.get("/data", headers={"If-None-Match": etag})
    assert resp2.status_code == 304
