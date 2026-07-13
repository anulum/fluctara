# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Static WASM Serving Smoke Test
"""Smoke tests for browser-WASM static asset serving and panel registration."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_STATIC = Path(__file__).resolve().parents[2] / "src" / "fluctara" / "static"


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


class TestWasmServing:
    def test_wasm_bundle_present(self) -> None:
        wasm_dir = _STATIC / "wasm"
        assert wasm_dir.is_dir(), "wasm directory must exist under static/"
        for fname in ("fluctara_wasm_bg.wasm", "fluctara_wasm.js", "fluctara_wasm.d.ts"):
            assert (wasm_dir / fname).is_file(), f"missing {fname}"

    def test_wasm_binary_served(self, client: TestClient) -> None:
        r = client.get("/static/wasm/fluctara_wasm_bg.wasm")
        assert r.status_code == 200
        assert r.headers.get("content-type", "").startswith("application/")
        assert len(r.content) > 1000  # real binary, not stub
        assert r.content[:4] == b"\x00asm"  # WASM magic number

    def test_wasm_js_loader_served(self, client: TestClient) -> None:
        r = client.get("/static/wasm/fluctara_wasm.js")
        assert r.status_code == 200
        assert "WasmAudioSynthesizer" in r.text
        assert "generate_binaural" in r.text
        assert "generate_isochronic" in r.text

    def test_wasm_loader_module_served(self, client: TestClient) -> None:
        r = client.get("/static/js/wasm-loader.js")
        assert r.status_code == 200
        assert "fluctaraWasm" in r.text
        assert "generateBinaural" in r.text
        assert "generateIsochronic" in r.text

    def test_index_html_loads_wasm(self, client: TestClient) -> None:
        r = client.get("/static/index.html")
        assert r.status_code == 200
        assert "wasm-loader.js" in r.text

    def test_audio_panel_uses_wasm(self) -> None:
        audio_js = (_STATIC / "js" / "panels" / "audio.js").read_text()
        assert "fluctaraWasm" in audio_js
        assert "generateBinaural" in audio_js
        assert "generateIsochronic" in audio_js
        assert "_samplesToWavBlob" in audio_js
