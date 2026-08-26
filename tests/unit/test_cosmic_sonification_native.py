# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Native Sonification Boundary
"""Cross-runtime fixture tests for the Rust-owned sonification renderer."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pytest

_ROOT = Path(__file__).resolve().parents[2]
_FIXTURE = _ROOT / "tests" / "fixtures" / "cosmic_sonification_v1_examples.json"


def test_native_renderer_matches_shared_contract() -> None:
    engine = pytest.importorskip("fluctara_engine")
    if not hasattr(engine, "py_render_sonification"):
        pytest.skip("installed extension predates the sonification binding")
    fixture = json.loads(_FIXTURE.read_text())
    channels, manifest_json = engine.py_render_sonification(
        json.dumps(fixture["renderer_request"], separators=(",", ":"), sort_keys=True)
    )
    manifest = json.loads(manifest_json)
    assert {key: manifest[key] for key in fixture["expected"]} == fixture["expected"]
    frame_major = np.asarray(channels, dtype="<f4").T
    assert manifest["pcm_sha256"] == hashlib.sha256(frame_major.tobytes()).hexdigest()
    assert np.max(np.abs(frame_major)) <= 0.2
    assert np.all(frame_major[0] == 0.0)
    assert np.all(frame_major[-1] == 0.0)


def test_native_renderer_rejects_malformed_json_and_bounds() -> None:
    engine = pytest.importorskip("fluctara_engine")
    if not hasattr(engine, "py_render_sonification"):
        pytest.skip("installed extension predates the sonification binding")
    with pytest.raises(ValueError, match="invalid sonification request"):
        engine.py_render_sonification('{"schema_version":')
    fixture = json.loads(_FIXTURE.read_text())["renderer_request"]
    fixture["events"][0]["frequency_hz"] = 20.0
    with pytest.raises(ValueError, match="frequency_hz"):
        engine.py_render_sonification(json.dumps(fixture))
