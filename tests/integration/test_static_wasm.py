# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Static WASM Serving Smoke Test
"""Smoke tests for browser-WASM static asset serving and panel registration."""

from __future__ import annotations

import json
import shutil
import subprocess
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
        for fname in (
            "fluctara_wasm_bg.wasm",
            "fluctara_wasm.js",
            "fluctara_wasm.d.ts",
            "fluctara_worklet_wasm_bg.wasm",
        ):
            assert (wasm_dir / fname).is_file(), f"missing {fname}"

    def test_wasm_binary_served(self, client: TestClient) -> None:
        r = client.get("/static/wasm/fluctara_wasm_bg.wasm")
        assert r.status_code == 200
        assert r.headers.get("content-type", "").startswith("application/")
        assert len(r.content) > 1000  # real binary, not stub
        assert r.content[:4] == b"\x00asm"  # WASM magic number

    def test_worklet_wasm_binary_served_and_within_budget(self, client: TestClient) -> None:
        r = client.get("/static/wasm/fluctara_worklet_wasm_bg.wasm")
        assert r.status_code == 200
        assert r.headers.get("content-type", "").startswith("application/")
        assert 1000 < len(r.content) <= 120_000
        assert r.content[:4] == b"\x00asm"

        node = shutil.which("node")
        assert node is not None, "node >= 18 required for WebAssembly import inspection"
        wasm_path = _STATIC / "wasm" / "fluctara_worklet_wasm_bg.wasm"
        out = subprocess.run(
            [
                node,
                "-e",
                (
                    "const fs = require('node:fs');"
                    f"const bytes = fs.readFileSync({json.dumps(str(wasm_path))});"
                    "const mod = new WebAssembly.Module(bytes);"
                    "console.log(JSON.stringify({"
                    "imports: WebAssembly.Module.imports(mod).length,"
                    "exports: WebAssembly.Module.exports(mod).map((e) => e.name)"
                    "}));"
                ),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        info = json.loads(out.stdout)
        assert info["imports"] == 0
        assert "closedloop_worklet_render_quantum" in info["exports"]

    def test_wasm_loader_recovers_after_failure_and_queries_sample_rate(
        self, tmp_path: Path
    ) -> None:
        node = shutil.which("node")
        assert node is not None, "node >= 18 required for wasm-loader.js behaviour verification"
        loader_mjs = tmp_path / "wasm-loader.mjs"
        loader_mjs.write_bytes((_STATIC / "js" / "wasm-loader.js").read_bytes())
        wasm_mjs = tmp_path / "fluctara_wasm.mjs"
        wasm_mjs.write_bytes((_STATIC / "wasm" / "fluctara_wasm.js").read_bytes())
        wasm_bg = _STATIC / "wasm" / "fluctara_wasm_bg.wasm"
        script = f"""
import assert from "node:assert/strict";
import fs from "node:fs";
import {{ pathToFileURL }} from "node:url";

const {{ createWasmLoader, DEFAULT_SAMPLE_RATE, detectAudioContextSampleRate }} = await import(
  pathToFileURL({json.dumps(str(loader_mjs))}).href
);

// 1. Sample rate detection queries AudioContext and defaults to 48000 Hz.
assert.equal(detectAudioContextSampleRate({{}}), DEFAULT_SAMPLE_RATE);
assert.equal(DEFAULT_SAMPLE_RATE, 48000);
assert.equal(
  detectAudioContextSampleRate({{ audioPanel: {{ _audioCtx: {{ sampleRate: 96000 }} }} }}),
  96000,
);
let closed = false;
assert.equal(
  detectAudioContextSampleRate({{
    AudioContext: class {{
      constructor() {{ this.sampleRate = 48000; }}
      close() {{ closed = true; return Promise.resolve(); }}
    }},
  }}),
  48000,
);
assert.equal(closed, true);
assert.equal(
  detectAudioContextSampleRate({{
    AudioContext: class {{ constructor() {{ throw new Error("blocked"); }} }},
  }}),
  48000,
);

// 2. Transient init failure clears _initPromise so a subsequent call recovers and succeeds.
let attempts = 0;
const warnings = [];
const wasmBytes = fs.readFileSync({json.dumps(str(wasm_bg))});
const loader = createWasmLoader({{
  host: {{ audioPanel: {{ _audioCtx: {{ sampleRate: 48000 }} }} }},
  warn: (...args) => warnings.push(args),
  wasmUrl: {{ module_or_path: wasmBytes }},
  importModule: async () => {{
    attempts += 1;
    if (attempts === 1) {{
      throw new Error("transient network error");
    }}
    return import(pathToFileURL({json.dumps(str(wasm_mjs))}).href);
  }},
}});

assert.equal(await loader.ready(), false);
assert.equal(await loader.generateBinaural(220, 10, 0.5, 32) === null, false);
assert.equal(attempts, 2);
assert.equal(warnings.length, 1);
assert.equal(loader.sampleRate(), 48000);

// 3. setSampleRate updates rate dynamically and validates range.
assert.equal(loader.setSampleRate(96000), 96000);
assert.equal(loader.sampleRate(), 96000);
const iso = await loader.generateIsochronic(220, 10, 0.5, 0.5, 64);
assert.equal(iso.length, 64);
assert.throws(() => loader.setSampleRate(100), RangeError);
assert.throws(() => loader.setSampleRate(Number.NaN), RangeError);
assert.throws(() => createWasmLoader({{ sampleRate: 0 }}), RangeError);

// 4. Concurrent ready() calls coalesce onto one import invocation.
loader.reset();
let coalescedAttempts = 0;
const loader2 = createWasmLoader({{
  sampleRate: 44100,
  wasmUrl: {{ module_or_path: wasmBytes }},
  importModule: async () => {{
    coalescedAttempts += 1;
    await new Promise((resolve) => setTimeout(resolve, 10));
    return import(pathToFileURL({json.dumps(str(wasm_mjs))}).href);
  }},
}});
const [r1, r2] = await Promise.all([loader2.ready(), loader2.ready()]);
assert.equal(r1, true);
assert.equal(r2, true);
assert.equal(coalescedAttempts, 1);
assert.equal(loader2.sampleRate(), 44100);
"""
        subprocess.run([node, "--input-type=module", "-e", script], check=True)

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
