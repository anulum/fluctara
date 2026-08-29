# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Native soundscape library parity
"""Native PyO3 replay, chunk, rejection, and package evidence tests."""

from __future__ import annotations

import builtins
import json
from importlib import import_module
from pathlib import Path
from typing import Any, Protocol, cast

import numpy as np
import pytest

from fluctara.audio.soundscape_library import (
    ACTIVE_SOURCE_VERSION,
    SoundscapePackageRequest,
    _canonical_digest,
    build_soundscape_package,
    list_soundscape_sources,
)
from fluctara.audio.synthesizer import AudioSynthesizer, ProceduralSoundscapeAssetParams

fluctara_engine = pytest.importorskip("fluctara_engine")

_ROOT = Path(__file__).parents[2]
_FIXTURE = _ROOT / "tests" / "fixtures" / "soundscape_library_v1_examples.json"
_SCHEMA = _ROOT / "schemas" / "fluctara.soundscape-library.v1.schema.json"


class _Validator(Protocol):
    def validate(self, instance: object) -> None:
        """Validate one JSON-compatible instance."""


class _ValidatorFactory(Protocol):
    def __call__(self, schema: dict[str, Any]) -> _Validator:
        """Construct a validator for one schema."""

    def check_schema(self, schema: dict[str, Any]) -> None:
        """Validate the schema itself."""


def test_all_active_native_sources_replay_with_truthful_manifests() -> None:
    engine = AudioSynthesizer(8_000)
    for source in list_soundscape_sources():
        params = ProceduralSoundscapeAssetParams(
            source_id=source["source_id"],
            frame_count=16_000,
        )
        first, first_manifest = engine.procedural_soundscape_asset(params)
        second, second_manifest = engine.procedural_soundscape_asset(params)
        np.testing.assert_array_equal(first, second)
        assert first_manifest == second_manifest
        assert first_manifest["passed"] is True
        assert first_manifest["repetition"] == {
            "block_frames": 8_000,
            "complete_blocks_observed": 2,
            "repeated_block_pairs": 0,
            "passed": True,
            "authority": "exact_one_second_pcm_block_identity_only_not_audible_repetition",
        }
        provenance = first_manifest["source"]["provenance"]
        assert provenance["source_class"] == "procedural_synthetic"
        assert provenance["field_recording"] is False
        assert provenance["third_party_assets"] is False


def test_native_absolute_frame_chunks_equal_whole() -> None:
    engine = AudioSynthesizer(8_000)
    whole, _ = engine.procedural_soundscape_asset(
        ProceduralSoundscapeAssetParams(
            source_id="procedural-gentle-ocean",
            frame_count=16_000,
        )
    )
    first, _ = engine.procedural_soundscape_asset(
        ProceduralSoundscapeAssetParams(
            source_id="procedural-gentle-ocean",
            frame_count=7_321,
        )
    )
    second, _ = engine.procedural_soundscape_asset(
        ProceduralSoundscapeAssetParams(
            source_id="procedural-gentle-ocean",
            start_frame=7_321,
            frame_count=8_679,
        )
    )
    np.testing.assert_array_equal(whole, np.concatenate([first, second]))
    assert abs(float(first[-1]) - float(second[0])) < 0.5


def test_native_binding_rejects_malformed_withdrawn_and_oversized_requests() -> None:
    with pytest.raises(ValueError, match="invalid soundscape build request"):
        fluctara_engine.py_build_procedural_soundscape_asset('{"schema_version":')
    withdrawn = json.dumps(
        {
            "schema_version": "fluctara.soundscape-build.v1",
            "source_id": "procedural-gentle-rain",
            "source_version": "0.9.0",
            "sample_rate_hz": 8_000,
            "start_frame": 0,
            "frame_count": 8_000,
        }
    )
    with pytest.raises(ValueError, match="not_active"):
        fluctara_engine.py_build_procedural_soundscape_asset(withdrawn)
    oversized = json.dumps(
        {
            "schema_version": "fluctara.soundscape-build.v1",
            "source_id": "procedural-gentle-rain",
            "source_version": ACTIVE_SOURCE_VERSION,
            "sample_rate_hz": 8_000,
            "start_frame": 0,
            "frame_count": 2_000_001,
        }
    )
    with pytest.raises(ValueError, match="frame_count_out_of_range"):
        fluctara_engine.py_build_procedural_soundscape_asset(oversized)


def test_python_native_boundary_rejects_invalid_parameters_and_returns(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = AudioSynthesizer(8_000)
    with pytest.raises(ValueError, match="start_frame"):
        engine.procedural_soundscape_asset(
            ProceduralSoundscapeAssetParams(
                source_id="procedural-gentle-rain",
                start_frame=-1,
            )
        )
    with pytest.raises(ValueError, match="frame_count"):
        engine.procedural_soundscape_asset(
            ProceduralSoundscapeAssetParams(
                source_id="procedural-gentle-rain",
                frame_count=0,
            )
        )
    monkeypatch.setattr(
        fluctara_engine,
        "py_build_procedural_soundscape_asset",
        lambda request: ([], "{}"),
    )
    with pytest.raises(RuntimeError, match="invalid PCM"):
        engine.procedural_soundscape_asset(
            ProceduralSoundscapeAssetParams(
                source_id="procedural-gentle-rain",
                frame_count=8,
            )
        )
    monkeypatch.setattr(
        fluctara_engine,
        "py_build_procedural_soundscape_asset",
        lambda request: ([0.0] * 8, "[]"),
    )
    with pytest.raises(RuntimeError, match="invalid manifest"):
        engine.procedural_soundscape_asset(
            ProceduralSoundscapeAssetParams(
                source_id="procedural-gentle-rain",
                frame_count=8,
            )
        )


def test_missing_native_verifiers_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    samples, manifest = AudioSynthesizer(8_000).procedural_soundscape_asset(
        ProceduralSoundscapeAssetParams(
            source_id="procedural-gentle-rain",
            frame_count=8_000,
        )
    )
    real_import = builtins.__import__

    def blocked_import(
        name: str,
        globals: dict[str, Any] | None = None,
        locals: dict[str, Any] | None = None,
        fromlist: tuple[str, ...] = (),
        level: int = 0,
    ) -> Any:
        if name == "fluctara_engine":
            raise ImportError("blocked for test")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", blocked_import)
    with pytest.raises(RuntimeError, match="library unavailable"):
        AudioSynthesizer(8_000).procedural_soundscape_asset(
            ProceduralSoundscapeAssetParams(
                source_id="procedural-gentle-rain",
                frame_count=8,
            )
        )
    monkeypatch.setattr(
        AudioSynthesizer,
        "procedural_soundscape_asset",
        lambda self, params: (samples, manifest),
    )
    with pytest.raises(RuntimeError, match="verifier unavailable"):
        build_soundscape_package(
            SoundscapePackageRequest(
                source_id="procedural-gentle-rain",
                sample_rate_hz=8_000,
                frame_count=8_000,
                purpose="programme_mix",
            ),
            environmental_mix_receipt={"passed": True},
        )


def test_native_package_passes_quality_and_codec_observations() -> None:
    package = build_soundscape_package(
        SoundscapePackageRequest(
            source_id="procedural-gentle-rain",
            sample_rate_hz=8_000,
            frame_count=8_000,
        )
    )
    assert package.passport["passed"] is True
    assert package.passport["quality_report"]["passed"] is True
    variants = package.passport["codec_variants"]
    assert [variant["codec_id"] for variant in variants] == [
        "wav_pcm_s16le",
        "wav_pcm_s24le",
        "wav_ieee_float32le",
    ]
    assert variants[-1]["survival_observation"]["max_absolute_error_linear"] == 0.0


def _passport_mismatch_report(passport: dict[str, Any], expected: str) -> str:
    """Describe a passport digest mismatch precisely enough to act on.

    The passport hashes twelve sections, and the component digests asserted
    above cover only some of them, so a bare digest comparison says only that
    *something* moved. This prints a digest per section and the passport itself,
    which turns the next occurrence into an answer instead of another
    investigation. The digest of a section is computed with the same canonical
    encoding the passport uses, so the two agree by construction.
    """

    sections = {
        key: _canonical_digest(value)
        for key, value in sorted(passport.items())
        if key != "passport_sha256"
    }
    lines = [
        f"passport digest mismatch: produced {passport['passport_sha256']}, fixture {expected}",
        "the component digests asserted above matched, so the difference is in a",
        "section none of them covers. Per-section digests of what was produced:",
    ]
    lines += [f"  {key}: {digest}" for key, digest in sections.items()]
    lines.append("produced passport (canonical JSON):")
    lines.append(json.dumps(passport, sort_keys=True, separators=(",", ":")))
    return "\n".join(lines)


def test_shared_fixture_validates_and_replays_exact_python_hashes() -> None:
    fixture = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    schema = json.loads(_SCHEMA.read_text(encoding="utf-8"))
    jsonschema = import_module("jsonschema")
    validator_factory = cast(_ValidatorFactory, jsonschema.Draft202012Validator)
    validator_factory.check_schema(schema)
    validator_factory(schema).validate(fixture)
    example = fixture["build_example"]
    request = example["request"]
    package = build_soundscape_package(
        SoundscapePackageRequest(
            source_id=request["source_id"],
            source_version=request["source_version"],
            sample_rate_hz=request["sample_rate_hz"],
            start_frame=request["start_frame"],
            frame_count=request["frame_count"],
            purpose=request["purpose"],
        )
    )
    manifest = package.passport["rust_build_manifest"]
    quality = package.passport["quality_report"]
    assert manifest["source"]["source_record_sha256"] == example["source_record_sha256"]
    assert manifest["request_sha256"] == example["request_sha256"]
    assert manifest["source_pcm_sha256"] == example["source_pcm_sha256"]
    assert manifest["manifest_sha256"] == example["manifest_sha256"]
    assert quality["audio_sha256"] == example["quality_audio_sha256"]
    assert quality["configuration_sha256"] == example["quality_configuration_sha256"]
    assert quality["receipt_sha256"] == example["quality_receipt_sha256"]
    assert package.passport["passport_sha256"] == example["passport_sha256"], (
        _passport_mismatch_report(package.passport, example["passport_sha256"])
    )
    assert package.archive_sha256 == example["archive_sha256"]


#: Floats the passport deliberately keeps finer than the canonical precision,
#: each with the reason it is safe to do so. A path absent from here must be at
#: canonical precision, because the alternative is an archive whose bytes are a
#: property of the machine that built it.
_FINER_THAN_CANONICAL = {
    # A maximum over bit-identical PCM, not a sum: it cannot differ by host.
    "/rust_build_manifest/maximum_adjacent_delta_linear",
    # Kept at twelve decimals so a near-lossless codec stays distinguishable
    # from a lossless one; at nine both would read as exactly 1.0.
    "/codec_variants[*]/survival_observation/correlation_by_channel[*]",
    # A maximum absolute difference, so again a selection and not a sum.
    "/codec_variants[*]/survival_observation/max_absolute_error_linear",
}


def _float_paths(node: Any, path: str = "") -> list[tuple[str, float]]:
    if isinstance(node, float):
        return [(path, node)]
    if isinstance(node, dict):
        found: list[tuple[str, float]] = []
        for key, value in node.items():
            found += _float_paths(value, f"{path}/{key}")
        return found
    if isinstance(node, list):
        found = []
        for value in node:
            found += _float_paths(value, f"{path}[*]")
        return found
    return []


def test_every_passport_float_is_reproducible_across_hosts() -> None:
    """The property the digest checks alone did not give.

    Bounding the passport *digest* left the archive moving, because the archive
    stores the passport document and the document still held a full-precision
    gated loudness sum. Two hosts then produced different archive bytes while
    every digest over the passport agreed. This asserts the document itself.
    """

    fixture = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    request = fixture["build_example"]["request"]
    package = build_soundscape_package(
        SoundscapePackageRequest(
            source_id=request["source_id"],
            source_version=request["source_version"],
            sample_rate_hz=request["sample_rate_hz"],
            start_frame=request["start_frame"],
            frame_count=request["frame_count"],
            purpose=request["purpose"],
        )
    )
    unstable = [
        (path, value)
        for path, value in _float_paths(package.passport)
        if path not in _FINER_THAN_CANONICAL and value != float(f"{value:.9f}")
    ]
    assert unstable == [], (
        "these passport floats are stored at full precision and will differ "
        f"between hosts, moving archive_sha256: {unstable}"
    )
