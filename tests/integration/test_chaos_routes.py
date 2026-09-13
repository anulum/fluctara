# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Chaos Routes

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient


def _registered_paths(app: FastAPI) -> set[str]:
    """All registered route paths, descending into nested router groups.

    Starlette >= 1.3 wraps included routers in `_IncludedRouter` objects that
    expose their children via `.original_router.routes` rather than a flat
    `.path`; walk recursively so route-registration checks are version-stable.
    """
    paths: set[str] = set()

    def walk(routes: Iterable[Any]) -> None:
        for route in routes:
            path = getattr(route, "path", None)
            if path is not None:
                paths.add(path)
            children = getattr(route, "routes", None) or getattr(
                getattr(route, "original_router", None), "routes", None
            )
            if children:
                walk(children)

    walk(app.routes)
    return paths


def test_chaos_route_registered(client: TestClient) -> None:
    routes = _registered_paths(cast(FastAPI, client.app))
    assert "/api/v1/audio/chaos" in routes


def test_chaos_returns_wav_on_numpy_floor(
    render_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The chaos modulator now has a NumPy floor, so without the Rust extension
    # the route returns real audio instead of 503. Force the no-Rust path so this
    # is deterministic whether or not the extension is installed.
    import fluctara.audio.synthesizer as audio_engine_module

    monkeypatch.setattr(audio_engine_module, "_HAS_RUST", False)
    resp = render_client.post(
        "/api/v1/audio/chaos",
        json={"attractor_type": "lorenz", "duration_s": 0.1},
        headers={"Idempotency-Key": "chaos-numpy-floor"},
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "audio/wav"
    assert resp.content[:4] == b"RIFF"


def test_chaos_returns_wav_with_rust(render_client: TestClient) -> None:
    try:
        from fluctara_engine import RustChaosEngine  # noqa: F401 — Rust availability probe
    except ImportError:
        import pytest

        pytest.skip("Rust engine not available")

    resp = render_client.post(
        "/api/v1/audio/chaos",
        json={"attractor_type": "lorenz", "duration_s": 0.1},
        headers={"Idempotency-Key": "chaos-rust"},
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "audio/wav"
    assert len(resp.content) > 44  # WAV header size


def test_binaural_chaos_route(render_client: TestClient) -> None:
    try:
        from fluctara_engine import RustChaosEngine  # noqa: F401 — Rust availability probe
    except ImportError:
        import pytest

        pytest.skip("Rust engine not available")
    resp = render_client.post(
        "/api/v1/audio/binaural/chaos",
        json={"carrier_hz": 400, "beat_hz": 10, "chaos_type": "lorenz", "duration_s": 0.1},
        headers={"Idempotency-Key": "binaural-chaos"},
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "audio/wav"


def test_isochronic_chaos_route(render_client: TestClient) -> None:
    try:
        from fluctara_engine import RustChaosEngine  # noqa: F401 — Rust availability probe
    except ImportError:
        import pytest

        pytest.skip("Rust engine not available")
    resp = render_client.post(
        "/api/v1/audio/isochronic/chaos",
        json={"carrier_hz": 340, "pulse_hz": 40, "chaos_type": "rossler", "duration_s": 0.1},
        headers={"Idempotency-Key": "isochronic-chaos"},
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "audio/wav"
