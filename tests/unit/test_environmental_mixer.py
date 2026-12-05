# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Environmental mixer Python contract tests
"""Python-side validation and exact Rust-binding request projection."""

from __future__ import annotations

import json
import sys
import types
from typing import Any

import numpy as np
import pytest

from fluctara.audio import (
    AudioSynthesizer,
    EnvironmentalMixParams,
    EnvironmentalProbeParams,
    EnvironmentalSourceParams,
)


def _params() -> EnvironmentalMixParams:
    return EnvironmentalMixParams(
        source=EnvironmentalSourceParams(kind="rain", source_id="rain-default", seed=73),
        channel_map=["left_ear", "right_ear"],
        bed_routes=[
            {"source_channel": 0, "output_channel": 0, "gain_db": 0.0},
            {"source_channel": 0, "output_channel": 1, "gain_db": 0.0},
        ],
        probes=[
            EnvironmentalProbeParams(
                probe_id="alpha",
                kind="binaural",
                channels=[0, 1],
                carrier_hz=400.0,
                secondary_carrier_hz=410.0,
            )
        ],
    )


def test_environmental_parameter_defaults_are_explicit() -> None:
    source = EnvironmentalSourceParams()
    assert source.kind == "rain"
    assert source.source_version == "fluctara-procedural-environment-v1"
    assert source.seed == 42
    params = _params()
    assert params.carrier_gain_db == 0.0
    assert params.bed_gain_db == -30.0
    assert params.true_peak_ceiling_dbtp == -1.0


@pytest.mark.parametrize(
    "channels, message",
    [
        ([], "at least one carrier channel"),
        ([np.zeros(8), np.zeros(7)], "identical frame counts"),
        ([np.array([0.0, np.nan])], "finite samples"),
        ([np.zeros((2, 2))], "one-dimensional"),
    ],
)
def test_environmental_mix_rejects_invalid_pcm_before_binding(
    channels: list[np.ndarray[Any, Any]], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        AudioSynthesizer(48_000).environmental_mix(channels, _params())


def test_environmental_mix_projects_canonical_versioned_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    def fake_mix(
        carrier_channels: list[list[float]], config_json: str
    ) -> tuple[list[list[float]], list[list[float]], str]:
        captured["config"] = json.loads(config_json)
        environment = [[0.0 for _ in channel] for channel in carrier_channels]
        receipt = {
            "schema_version": "fluctara.environmental_mix_receipt.v1",
            "passed": True,
            "receipt_sha256": "a" * 64,
            "boundary": "not_audibility_efficacy_unchanged_impact_or_hardware_evidence",
        }
        return carrier_channels, environment, json.dumps(receipt)

    module = types.ModuleType("fluctara_engine")
    monkeypatch.setattr(module, "py_mix_environmental_soundscape", fake_mix, raising=False)
    monkeypatch.setitem(sys.modules, "fluctara_engine", module)

    left = np.linspace(-0.1, 0.1, 64, dtype=np.float32)
    right = np.linspace(0.1, -0.1, 64, dtype=np.float32)
    output, environment, receipt = AudioSynthesizer(48_000).environmental_mix(
        [left, right], _params()
    )

    config = captured["config"]
    assert config["schema_version"] == "fluctara.environmental_mix.v1"
    assert config["frame_count"] == 64
    assert config["sample_rate_hz"] == 48_000
    assert config["source"] == {
        "kind": "rain",
        "seed": 73,
        "source_id": "rain-default",
        "source_version": "fluctara-procedural-environment-v1",
    }
    assert config["channel_map"] == ["left_ear", "right_ear"]
    assert config["probes"][0]["secondary_carrier_hz"] == 410.0
    assert np.array_equal(output[0], left)
    assert np.count_nonzero(environment[1]) == 0
    assert receipt["passed"] is True


def test_environmental_mix_missing_authoritative_binding_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = types.ModuleType("fluctara_engine")
    monkeypatch.setitem(sys.modules, "fluctara_engine", module)
    carrier = np.zeros(64, dtype=np.float32)
    with pytest.raises(RuntimeError, match="authoritative environmental mixer unavailable"):
        AudioSynthesizer(48_000).environmental_mix([carrier, carrier], _params())


def test_environmental_mix_rejects_before_large_python_list_conversion() -> None:
    carrier = np.zeros(1_000_001, dtype=np.float32)
    with pytest.raises(ValueError, match="Python boundary sample budget"):
        AudioSynthesizer(48_000).environmental_mix([carrier, carrier], _params())


@pytest.mark.parametrize("budget", [0, -1, 3_840_001, True, 1.5])
def test_environmental_mix_refuses_invalid_explicit_budget(budget: int) -> None:
    carrier = np.zeros(64, dtype=np.float32)
    with pytest.raises(ValueError, match="sample_budget must"):
        AudioSynthesizer(48_000).environmental_mix(
            [carrier, carrier], _params(), sample_budget=budget
        )


def test_environmental_mix_enforces_explicit_lower_budget() -> None:
    carrier = np.zeros(64, dtype=np.float32)
    with pytest.raises(ValueError, match="Python boundary sample budget"):
        AudioSynthesizer(48_000).environmental_mix([carrier, carrier], _params(), sample_budget=127)
