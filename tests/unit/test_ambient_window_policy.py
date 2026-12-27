# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Native multi-probe captured-window regression tests
"""Exercise aggregate observations, routed native PCM and provenance refusal."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from importlib.util import find_spec
from pathlib import Path

import numpy as np
import numpy.typing as npt
import pytest

from fluctara.audio.ambient_policy import AmbientQualificationRequest, qualify_ambient_interval
from fluctara.audio.synthesizer import AudioSynthesizer, BinauralParams, IsochronicParams
from fluctara.contracts.ambient_playback import AmbientInterval
from fluctara.contracts.ambient_qualification import AmbientWindowProbe, AmbientWindowRequest

METADATA = b'{"origin":"native-test-input-not-browser"}'


def window_input(rate: int = 48000) -> tuple[npt.NDArray[np.float32], AmbientWindowRequest]:
    """Build native mixed input for policy tests, not browser evidence."""
    synth = AudioSynthesizer(rate)
    tone = synth.binaural(BinauralParams(237.25, 1.6, 0.2, 0.7), 2.5)
    pulse = synth.isochronic(IsochronicParams(731.5, 1.6, 0.15, 0.63, 220), 2.5)
    pcm = np.asarray([channel + pulse for channel in tone], dtype=np.float32)
    request = AmbientWindowRequest(
        schema_version="fluctara.ambient-window-request.v1",
        source_id="procedural-gentle-rain",
        source_version="1.0.0",
        sample_rate_hz=rate,
        start_frame=12345,
        frame_count=int(rate * 2.5),
        request_id="window-test",
        playback_epoch=2,
        selection_revision=1,
        carrier_pcm_sha256=hashlib.sha256(pcm.astype("<f4").tobytes()).hexdigest(),
        capture_metadata_sha256=hashlib.sha256(METADATA).hexdigest(),
        probes=(
            AmbientWindowProbe(
                probe_id="first", kind="binaural", carrier_hz=237.25, secondary_carrier_hz=238.85
            ),
            AmbientWindowProbe(
                probe_id="second", kind="isochronic", carrier_hz=731.5, modulation_hz=1.6
            ),
        ),
        bed_gain_db=-36.0,
        bed_route_gain_db=(-6.0, -3.0),
    )
    return pcm, request


@pytest.mark.skipif(find_spec("fluctara_engine") is not None, reason="Python-only runtime")
def test_missing_native_renderer_refuses_window_without_changing_carrier() -> None:
    from fluctara.audio.ambient_chunks import AmbientChunkError

    pcm, request = window_input()
    before = pcm.copy()
    with pytest.raises(AmbientChunkError, match="ambient_renderer_unavailable") as failure:
        qualify_ambient_interval(pcm, request, capture_metadata=METADATA)
    assert failure.value.status == 503
    assert np.array_equal(pcm, before)


@pytest.mark.parametrize("rate", [44100, 48000])
def test_native_multi_probe_window_has_exact_source_routes_and_carrier(rate: int) -> None:
    pytest.importorskip("fluctara_engine")
    pcm, request = window_input(rate)
    before = pcm.copy()
    result = qualify_ambient_interval(pcm, request, capture_metadata=METADATA)
    assert result.passed and result.reasons == []
    assert result.schema_version == "fluctara.ambient-window-observation.v1"
    assert result.authority == "aggregate_window_observations_not_scene_or_runtime_permission"
    assert np.array_equal(pcm, before)
    assert sum(header.frame_count for header in result.source_intervals) == request.frame_count
    receipt = result.native_receipt
    assert receipt is not None
    assert receipt["carrier_gain_db"] == 0
    assert receipt["bed_gain_db"] == -36
    assert receipt["bed_routes"] == [
        {"source_channel": 0, "output_channel": 0, "gain_db": -6.0},
        {"source_channel": 0, "output_channel": 1, "gain_db": -3.0},
    ]
    observations = receipt["probes"]
    assert isinstance(observations, list) and len(observations) == 2
    assert all(isinstance(probe, dict) and probe["passed"] is True for probe in observations)
    assert AmbientWindowRequest.model_validate_json(request.model_dump_json()) == request


@pytest.mark.parametrize("metadata", [None, b"", b"changed", b"x" * 65537])
def test_metadata_custody_refuses_missing_changed_or_oversized_bytes(
    metadata: bytes | None,
) -> None:
    pcm, request = window_input()
    with pytest.raises(ValueError, match="metadata"):
        qualify_ambient_interval(pcm, request, capture_metadata=metadata)


@pytest.mark.parametrize(
    "changes",
    [
        {"sample_rate_hz": 96000},
        {"frame_count": 95999},
        {"frame_count": 1920001},
        {"frame_count": 1764001, "sample_rate_hz": 44100},
        {"start_frame": 2**53 - 1},
        {"bed_route_gain_db": (1.0, 0.0)},
        {"bed_route_gain_db": (float("nan"), 0.0)},
        {"bed_route_gain_db": (-121.0, 0.0)},
        {"bed_gain_db": 1.0},
        {"schema_version": "fluctara.ambient-window-request.v2"},
        {"capture_metadata_sha256": "wrong"},
        {"probes": ()},
    ],
)
def test_window_contract_rejects_invalid_allocation_and_identity(
    changes: dict[str, object],
) -> None:
    _, request = window_input()
    with pytest.raises(ValueError):
        AmbientWindowRequest.model_validate({**request.model_dump(), **changes})


@pytest.mark.parametrize(
    "changes",
    [
        {"secondary_carrier_hz": None},
        {"modulation_hz": 1.6},
        {"secondary_carrier_hz": 237.25},
        {"secondary_carrier_hz": 400.0},
        {"secondary_carrier_hz": 237.35},
        {"carrier_hz": 0.0},
    ],
)
def test_binaural_probe_validity_and_four_cycle_duration(changes: dict[str, object]) -> None:
    _, request = window_input()
    probes = [probe.model_dump() for probe in request.probes]
    probes[0].update(changes)
    with pytest.raises(ValueError):
        AmbientWindowRequest.model_validate({**request.model_dump(), "probes": tuple(probes)})


@pytest.mark.parametrize("changes", [{"modulation_hz": None}, {"secondary_carrier_hz": 740.0}])
def test_isochronic_probe_rejects_ambiguous_fields(changes: dict[str, object]) -> None:
    _, request = window_input()
    probes = [probe.model_dump() for probe in request.probes]
    probes[1].update(changes)
    with pytest.raises(ValueError):
        AmbientWindowRequest.model_validate({**request.model_dump(), "probes": tuple(probes)})


def test_duplicate_probes_are_refused() -> None:
    _, request = window_input()
    with pytest.raises(ValueError, match="duplicate"):
        AmbientWindowRequest.model_validate(
            {**request.model_dump(), "probes": (request.probes[0],) * 2}
        )


def test_legacy_contract_cannot_silently_accept_post_route_metadata() -> None:
    pcm, window = window_input()
    request = AmbientQualificationRequest.model_validate(
        {
            **window.model_dump(include=set(AmbientInterval.model_fields)),
            "schema_version": "fluctara.ambient-qualification-request.v2",
            "carrier_pcm_sha256": window.carrier_pcm_sha256,
            "carrier_kind": "binaural",
            "carrier_hz": 237.25,
            "secondary_carrier_hz": 238.85,
        }
    )
    with pytest.raises(ValueError, match="legacy"):
        qualify_ambient_interval(pcm, request, capture_metadata=METADATA)


@pytest.mark.parametrize("amplitude", [0.95, 1e-9])
def test_window_refusal_preserves_carrier(amplitude: float) -> None:
    pytest.importorskip("fluctara_engine")
    pcm, request = window_input()
    pcm *= amplitude / np.max(np.abs(pcm))
    request = AmbientWindowRequest.model_validate(
        {
            **request.model_dump(),
            "carrier_pcm_sha256": hashlib.sha256(pcm.tobytes()).hexdigest(),
        }
    )
    before = pcm.copy()
    result = qualify_ambient_interval(pcm, request, capture_metadata=METADATA)
    assert not result.passed and result.reasons
    assert result.authority == "aggregate_window_observations_not_scene_or_runtime_permission"
    assert np.array_equal(pcm, before)


def test_real_cli_reads_window_metadata_and_preserves_evidence(tmp_path: Path) -> None:
    pytest.importorskip("fluctara_engine")
    pcm, request = window_input()
    request_path, carrier_path, metadata_path = [
        tmp_path / name for name in ("request.json", "carrier.f32", "metadata.json")
    ]
    request_path.write_text(request.model_dump_json())
    carrier_path.write_bytes(pcm.tobytes())
    metadata_path.write_bytes(METADATA)
    output = tmp_path / "receipt.json"
    command = [
        sys.executable,
        "tools/qualify_ambient_interval.py",
        "--request",
        str(request_path),
        "--carrier",
        str(carrier_path),
        "--capture-metadata",
        str(metadata_path),
        "--output",
        str(output),
    ]
    result = subprocess.run(command, capture_output=True, text=True, check=False, timeout=120)
    assert result.returncode == 0, result.stderr
    saved = output.read_bytes()
    assert (
        json.loads(saved)["request"]["capture_metadata_sha256"]
        == hashlib.sha256(METADATA).hexdigest()
    )
    replay = subprocess.run(command, capture_output=True, text=True, check=False, timeout=120)
    assert replay.returncode == 2 and output.read_bytes() == saved
