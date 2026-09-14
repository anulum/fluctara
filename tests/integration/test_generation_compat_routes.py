# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Generation Compatibility Routes
"""Legacy CCW generation aliases: blueprints and multi-carrier and multichannel renders."""

from __future__ import annotations

import io
import zipfile

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

#: The legacy render aliases build mix requests from carriers without a ``type``. With the
#: compiled engine they always failed; typed mix requests now refuse them before rendering.
#: These tests describe the intended legacy contract until the aliases are rebuilt on their
#: original synthesis, and must start passing then.
legacy_render_rebuild_pending = pytest.mark.xfail(
    raises=ValidationError,
    strict=True,
    reason="legacy render aliases send untyped carriers; rebuild on their original synthesis",
)


def test_quick_generate_returns_blueprint(client: TestClient) -> None:
    """A quick generation returns a blueprint for the requested goal."""
    response = client.post(
        "/quick-generate",
        json={
            "goal": "focus",
            "user_id": "compat_quick",
            "duration_minutes": 10,
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "generated"
    assert "blueprint" in body
    assert body["blueprint"]["goal"] == "focus"


def test_generate_preset_returns_blueprint(client: TestClient) -> None:
    """A preset generation returns a blueprint named after the preset."""
    response = client.post(
        "/generate-preset",
        json={
            "preset_name": "legacy_focus",
            "goal": "focus",
            "duration_minutes": 20,
            "carrier_frequency": 432.0,
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "generated"
    assert body["blueprint"]["goal"] == "focus"
    assert body["blueprint"]["user_id"] == "legacy_focus"


@legacy_render_rebuild_pending
def test_generate_multicarrier_returns_wav(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The legacy multi-carrier alias answers with a WAV."""
    import numpy as np

    class _Engine:
        def mix(self, params: object, duration_s: float) -> tuple[object, object]:
            length = max(16, int(duration_s))
            data = np.zeros(length, dtype=np.float32)
            return data, data

    monkeypatch.setattr("fluctara.api.v1.audio._lazy_engine", lambda sr: _Engine())
    response = client.post(
        "/generate-multicarrier",
        json={
            "carriers": [
                {"carrier_hz": 400.0, "beat_hz": 10.0, "amplitude": 0.8},
                {"carrier_hz": 432.0, "beat_hz": 7.83, "amplitude": 0.7},
            ],
            "duration_minutes": 1,
        },
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("audio/wav")


@legacy_render_rebuild_pending
def test_generate_multichannel_returns_zip(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The legacy multichannel alias answers with a ZIP of stems."""
    import numpy as np

    class _Engine:
        def mix_multichannel(self, params: object, duration_s: float) -> dict[str, object]:
            return {"ch0": np.zeros(32, dtype=np.float32), "ch1": np.zeros(32, dtype=np.float32)}

    monkeypatch.setattr("fluctara.api.v1.audio._lazy_engine", lambda sr: _Engine())
    response = client.post(
        "/generate-multichannel",
        json={
            "ear_enabled": True,
            "body_channels": [
                {"metatron_node": "head_crown", "carrier_hz": 936.0, "modulation_hz": 10.0},
            ],
            "duration_minutes": 1,
        },
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/zip")
    with zipfile.ZipFile(io.BytesIO(response.content)) as zf:
        assert zf.namelist()


@legacy_render_rebuild_pending
def test_generate_full_body_multichannel_returns_zip(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The legacy full-body alias answers with a ZIP of stems."""
    import numpy as np

    class _Engine:
        def mix_multichannel(self, params: object, duration_s: float) -> dict[str, object]:
            return {"ch0": np.zeros(16, dtype=np.float32)}

    monkeypatch.setattr("fluctara.api.v1.audio._lazy_engine", lambda sr: _Engine())
    response = client.post("/generate-multichannel/full-body", json={"duration_minutes": 1})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/zip")
