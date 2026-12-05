# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Commercial Audio Release Gate Tests
"""Determinism, bypass resistance, tamper failure and recoverable rollback."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any, Literal

import numpy as np
import pytest

import fluctara.audio.release as release_module
from fluctara.audio.quality import QualityConfig, analyze_wav_quality
from fluctara.audio.release import (
    MASTER_FILENAME,
    RECEIPT_FILENAME,
    ApprovedMasterReference,
    AudioReleaseRequest,
    AudioReleaseViolation,
    build_release_receipt,
    load_release_candidate,
    load_rollback_candidate,
    rollback_release_candidate,
    verify_release_receipt,
    verify_rollback_receipt,
    write_release_candidate,
)
from fluctara.audio.synthesizer import stereo_to_wav_bytes

_APPROVED_SOURCE_SHA256 = "e02ca4d9e83d35c2811b73fb6de5744c308bc0fdd4d5483bb0ebffaf1eac9b11"
_APPROVED_AUDIO_SHA256 = "c3715826fac8b18dc7d284b1e09bf32cf4832f36dad1a4d509e0454d2853723c"
_APPROVED_CONFIGURATION_SHA256 = "a35b6f83a82c7f3302b2b9943b036e4331b9d1a878b92c80a717f6206b783065"


def _master(amplitude: float = 0.1) -> bytes:
    sample_rate = 48_000
    time = np.arange(sample_rate // 2, dtype=np.float64) / sample_rate
    left = amplitude * np.sin(2 * np.pi * 997 * time)
    right = amplitude * np.sin(2 * np.pi * 1013 * time + 0.4)
    return stereo_to_wav_bytes(left.astype(np.float32), right.astype(np.float32), sample_rate, 24)


def _request(
    _wav: bytes,
    *,
    origin: Literal["generated", "manual_upload", "ui_upload", "migration"] = "generated",
    tier: str = "master",
) -> AudioReleaseRequest:
    config = QualityConfig()
    return AudioReleaseRequest(
        release_id="release.alpha-focus.1",
        programme_id="programme.alpha-focus",
        programme_version="1.0.0",
        asset_id="asset.alpha-focus.master",
        asset_version="1.0.0",
        source_origin=origin,
        commercial_tier=tier,
        passport_sha256="a" * 64,
        quality_config=config,
        approved_master=ApprovedMasterReference(
            reference_id="approved.alpha-focus.1",
            source_container_sha256=_APPROVED_SOURCE_SHA256,
            audio_sha256=_APPROVED_AUDIO_SHA256,
            configuration_sha256=_APPROVED_CONFIGURATION_SHA256,
        ),
    )


def _rehash(receipt: dict[str, object]) -> None:
    core = dict(receipt)
    core.pop("release_receipt_sha256", None)
    receipt["release_receipt_sha256"] = hashlib.sha256(
        json.dumps(core, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def test_approved_master_reproduces_exact_candidate_receipt() -> None:
    wav = _master()
    observed = analyze_wav_quality(wav, QualityConfig())
    assert observed["source_container_sha256"] == _APPROVED_SOURCE_SHA256
    assert observed["audio_sha256"] == _APPROVED_AUDIO_SHA256
    assert observed["configuration_sha256"] == _APPROVED_CONFIGURATION_SHA256
    request = _request(wav)
    first = build_release_receipt(wav, request)
    second = build_release_receipt(wav, request)
    assert first == second
    assert first["release_state"] == "candidate_not_published"
    assert first["passport_sha256"] == "a" * 64
    assert (
        first["request_sha256"]
        == hashlib.sha256(
            json.dumps(first["release_request"], sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
    )
    assert first["artifact"] == {
        "filename": "master.wav",
        "sha256": first["quality_report"]["source_container_sha256"],
        "bytes": len(wav),
    }
    assert first["toolchain"]["quality_algorithm"] == "fluctara-aqk-bs1770-5-v2"
    assert verify_release_receipt(first, wav)


@pytest.mark.parametrize("origin", ["generated", "manual_upload", "ui_upload", "migration"])
@pytest.mark.parametrize("tier", ["sample", "essential", "master", "collection"])
def test_every_origin_and_price_tier_runs_the_identical_gate(
    origin: Literal["generated", "manual_upload", "ui_upload", "migration"], tier: str
) -> None:
    wav = _master()
    receipt = build_release_receipt(wav, _request(wav, origin=origin, tier=tier))
    assert receipt["quality_report"]["passed"] is True
    assert receipt["source_origin"] == origin
    assert receipt["commercial_tier"] == tier
    assert receipt["quality_receipt_sha256"] == receipt["quality_report"]["receipt_sha256"]


def test_known_bad_master_and_unapproved_bytes_fail_without_candidate(tmp_path: Path) -> None:
    approved = _master()
    request = _request(approved)
    clipped = _master(1.2)
    with pytest.raises(AudioReleaseViolation, match="quality gate failed"):
        build_release_receipt(clipped, request)

    altered_but_quiet = _master(0.08)
    with pytest.raises(AudioReleaseViolation, match="approved master"):
        build_release_receipt(altered_but_quiet, request)

    source = tmp_path / "bad.wav"
    source.write_bytes(clipped)
    output = tmp_path / "candidates"
    with pytest.raises(AudioReleaseViolation):
        write_release_candidate(source, request, output)
    assert list(output.iterdir()) == []


def test_receipt_passport_quality_tool_and_artifact_tampering_fail() -> None:
    wav = _master()
    receipt = build_release_receipt(wav, _request(wav))
    mutations = [
        receipt | {"passport_sha256": "b" * 64},
        receipt | {"release_state": "published"},
        receipt | {"quality_receipt_sha256": "0" * 64},
        receipt | {"artifact": receipt["artifact"] | {"bytes": 1}},
        receipt | {"toolchain": receipt["toolchain"] | {"python": "0"}},
    ]
    assert all(not verify_release_receipt(mutation, wav) for mutation in mutations)
    assert not verify_release_receipt(receipt, wav + b"x")

    forged = dict(receipt)
    forged["quality_report"] = dict(receipt["quality_report"])
    forged["quality_report"]["passed"] = False
    core = dict(forged)
    core.pop("release_receipt_sha256")
    # Rehashing only the outer envelope cannot make modified quality evidence valid.
    forged["release_receipt_sha256"] = hashlib.sha256(
        json.dumps(core, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    assert not verify_release_receipt(forged, wav)


def test_rehashed_semantic_bypasses_still_fail() -> None:
    wav = _master()
    receipt = build_release_receipt(wav, _request(wav))

    published = dict(receipt)
    published["release_state"] = "published"
    _rehash(published)
    assert not verify_release_receipt(published, wav)

    unlinked_passport = dict(receipt)
    unlinked_passport["passport_sha256"] = "b" * 64
    _rehash(unlinked_passport)
    assert not verify_release_receipt(unlinked_passport, wav)

    unlinked_quality = dict(receipt)
    unlinked_quality["quality_receipt_sha256"] = "0" * 64
    _rehash(unlinked_quality)
    assert not verify_release_receipt(unlinked_quality, wav)

    extra = dict(receipt)
    extra["bypass"] = True
    _rehash(extra)
    assert not verify_release_receipt(extra, wav)

    malformed = dict(receipt)
    malformed["artifact"] = {"filename": "master.wav", "sha256": object(), "bytes": 1}
    assert not verify_release_receipt(malformed, wav)


def test_request_round_trip_is_closed_and_hash_validated() -> None:
    request = _request(_master())
    assert AudioReleaseRequest.from_wire(request.to_wire()) == request
    extra = request.to_wire() | {"bypass": True}
    with pytest.raises(AudioReleaseViolation, match="fields"):
        AudioReleaseRequest.from_wire(extra)
    invalid = request.to_wire()
    invalid["passport_sha256"] = "not-a-hash"
    with pytest.raises(AudioReleaseViolation, match="passport_sha256"):
        AudioReleaseRequest.from_wire(invalid)
    with pytest.raises(AudioReleaseViolation, match="identifier"):
        replace(request, release_id="../escape").validate()
    with pytest.raises(AudioReleaseViolation, match="boundaries"):
        replace(request, boundaries=(20, 10)).validate()
    with pytest.raises(AudioReleaseViolation, match="boundaries"):
        replace(request, boundaries=(True,)).validate()
    # A stored request arrives untyped, so values outside the closed vocabulary
    # reach validate() as plain strings.
    unsupported_schema: dict[str, Any] = {"schema_version": "unsupported"}
    with pytest.raises(AudioReleaseViolation, match="schema"):
        replace(request, **unsupported_schema).validate()
    side_door: dict[str, Any] = {"source_origin": "side-door"}
    with pytest.raises(AudioReleaseViolation, match="source_origin"):
        replace(request, **side_door).validate()
    with pytest.raises(AudioReleaseViolation, match="prior_release"):
        replace(request, prior_release_receipt_sha256="bad").validate()

    missing = request.to_wire()
    missing.pop("quality_config")
    missing["bypass"] = True
    with pytest.raises(AudioReleaseViolation, match="fields"):
        AudioReleaseRequest.from_wire(missing)
    malformed = request.to_wire()
    malformed["quality_config"] = None
    with pytest.raises(AudioReleaseViolation, match="invalid values"):
        AudioReleaseRequest.from_wire(malformed)


def test_receipt_verifier_rejects_each_closed_contract_break(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wav = _master()
    receipt = build_release_receipt(wav, _request(wav))

    mutations: list[dict[str, object]] = []
    for key, value in (
        ("quality_report", []),
        ("release_request", []),
        ("release_request", receipt["release_request"] | {"bypass": True}),
        ("request_sha256", "0" * 64),
        ("toolchain", []),
        ("artifact", {"filename": "other.wav", "sha256": "0" * 64, "bytes": 1}),
    ):
        mutation = dict(receipt)
        mutation[key] = value
        _rehash(mutation)
        mutations.append(mutation)
    assert all(not verify_release_receipt(mutation, wav) for mutation in mutations)

    monkeypatch.setattr(
        release_module,
        "release_toolchain",
        lambda: (_ for _ in ()).throw(OSError("unreadable source")),
    )
    assert not verify_release_receipt(receipt, wav)


def test_candidate_write_verify_and_recoverable_rollback(tmp_path: Path) -> None:
    wav = _master()
    request = _request(wav)
    source = tmp_path / "source.wav"
    source.write_bytes(wav)
    candidate = write_release_candidate(source, request, tmp_path / "candidates")
    assert candidate.name == request.release_id
    assert {path.name for path in candidate.iterdir()} == {MASTER_FILENAME, RECEIPT_FILENAME}
    receipt, stored = load_release_candidate(candidate)
    assert stored == wav
    assert verify_release_receipt(receipt, stored)
    with pytest.raises(AudioReleaseViolation, match="already exists"):
        write_release_candidate(source, request, tmp_path / "candidates")

    rollback = rollback_release_candidate(candidate, tmp_path / "rollback")
    assert rollback["state"] == "candidate_withdrawn_recoverable"
    assert rollback["deleted"] is False
    assert verify_rollback_receipt(rollback, receipt)
    assert not candidate.exists()
    custody = tmp_path / "rollback" / rollback["custody_directory"]
    assert (custody / MASTER_FILENAME).read_bytes() == wav
    assert (custody / "rollback-receipt.json").is_file()
    loaded_rollback, loaded_release, loaded_wav = load_rollback_candidate(custody)
    assert loaded_rollback == rollback
    assert loaded_release == receipt
    assert loaded_wav == wav

    altered = dict(rollback)
    altered["deleted"] = True
    assert not verify_rollback_receipt(altered, receipt)


def test_candidate_verification_rejects_extra_files_and_modified_master(tmp_path: Path) -> None:
    wav = _master()
    source = tmp_path / "source.wav"
    source.write_bytes(wav)
    candidate = write_release_candidate(source, _request(wav), tmp_path / "candidates")
    (candidate / "bypass.txt").write_text("unchecked", encoding="utf-8")
    with pytest.raises(AudioReleaseViolation, match="unexpected files"):
        load_release_candidate(candidate)
    (candidate / "bypass.txt").unlink()
    (candidate / MASTER_FILENAME).write_bytes(wav + b"x")
    with pytest.raises(AudioReleaseViolation, match="verification failed"):
        load_release_candidate(candidate)


def test_candidate_filesystem_failures_leave_no_partial_candidate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    wav = _master()
    request = _request(wav)
    source = tmp_path / "source.wav"
    source.write_bytes(wav)
    source_directory = tmp_path / "source-directory"
    source_directory.mkdir()
    with pytest.raises(AudioReleaseViolation, match="non-symlink"):
        write_release_candidate(source_directory, request, tmp_path / "invalid")

    output = tmp_path / "atomic"

    def fail_rename(_path: Path, _target: Path) -> Path:
        raise OSError("simulated rename failure")

    monkeypatch.setattr(Path, "rename", fail_rename)
    with pytest.raises(OSError, match="simulated"):
        write_release_candidate(source, request, output)
    assert list(output.iterdir()) == []


def test_candidate_loader_rejects_file_symlink_json_and_directory_identity(tmp_path: Path) -> None:
    wav = _master()
    request = _request(wav)
    source = tmp_path / "source.wav"
    source.write_bytes(wav)

    not_directory = tmp_path / "not-directory"
    not_directory.write_text("x", encoding="utf-8")
    with pytest.raises(AudioReleaseViolation, match="regular directory"):
        load_release_candidate(not_directory)

    symlink_candidate = write_release_candidate(source, request, tmp_path / "symlink-case")
    (symlink_candidate / MASTER_FILENAME).unlink()
    (symlink_candidate / MASTER_FILENAME).symlink_to(source)
    with pytest.raises(AudioReleaseViolation, match="cannot be symlinks"):
        load_release_candidate(symlink_candidate)

    json_candidate = write_release_candidate(source, request, tmp_path / "json-case")
    (json_candidate / RECEIPT_FILENAME).write_text("{", encoding="utf-8")
    with pytest.raises(AudioReleaseViolation, match="unreadable"):
        load_release_candidate(json_candidate)

    renamed_candidate = write_release_candidate(source, request, tmp_path / "identity-case")
    renamed = renamed_candidate.with_name("wrong-release-id")
    renamed_candidate.rename(renamed)
    with pytest.raises(AudioReleaseViolation, match="directory does not match"):
        load_release_candidate(renamed)


def test_source_candidate_and_rollback_symlinks_fail_closed(tmp_path: Path) -> None:
    wav = _master()
    real_source = tmp_path / "real.wav"
    real_source.write_bytes(wav)
    source_link = tmp_path / "linked.wav"
    source_link.symlink_to(real_source)
    with pytest.raises(AudioReleaseViolation, match="non-symlink"):
        write_release_candidate(source_link, _request(wav), tmp_path / "candidates")

    candidate = write_release_candidate(real_source, _request(wav), tmp_path / "candidates")
    candidate_link = tmp_path / "candidate-link"
    candidate_link.symlink_to(candidate, target_is_directory=True)
    with pytest.raises(AudioReleaseViolation, match="regular directory"):
        load_release_candidate(candidate_link)

    rollback = rollback_release_candidate(candidate, tmp_path / "rollback")
    custody = tmp_path / "rollback" / rollback["custody_directory"]
    rollback_link = tmp_path / "rollback-link"
    rollback_link.symlink_to(custody, target_is_directory=True)
    with pytest.raises(AudioReleaseViolation, match="regular directory"):
        load_rollback_candidate(rollback_link)


def test_rollback_contract_and_filesystem_failures_fail_closed(tmp_path: Path) -> None:
    wav = _master()
    source = tmp_path / "source.wav"
    source.write_bytes(wav)
    request = _request(wav)
    candidate = write_release_candidate(source, request, tmp_path / "candidates")
    release_receipt, _ = load_release_candidate(candidate)
    rollback = rollback_release_candidate(candidate, tmp_path / "rollback")
    custody = tmp_path / "rollback" / rollback["custody_directory"]

    assert verify_rollback_receipt(rollback)
    malformed = dict(rollback)
    malformed["release_receipt_sha256"] = "bad"
    assert not verify_rollback_receipt(malformed, release_receipt)
    wrong_custody = dict(rollback)
    wrong_custody["custody_directory"] = "other"
    assert not verify_rollback_receipt(wrong_custody, release_receipt)
    wrong_digest = dict(rollback)
    wrong_digest["rollback_receipt_sha256"] = "0" * 64
    assert not verify_rollback_receipt(wrong_digest, release_receipt)

    rollback_file = custody / "rollback-receipt.json"
    rollback_file.write_text("{", encoding="utf-8")
    with pytest.raises(AudioReleaseViolation, match="unreadable"):
        load_rollback_candidate(custody)

    second_candidate = write_release_candidate(source, request, tmp_path / "second-candidate")
    with pytest.raises(AudioReleaseViolation, match="destination already exists"):
        rollback_release_candidate(second_candidate, tmp_path / "rollback")


def test_cli_build_verify_rollback_and_verify_rollback(tmp_path: Path) -> None:
    wav = _master()
    source = tmp_path / "source.wav"
    source.write_bytes(wav)
    request_path = tmp_path / "request.json"
    request_path.write_text(
        json.dumps(_request(wav, origin="ui_upload").to_wire()), encoding="utf-8"
    )
    tool = Path(__file__).resolve().parents[2] / "tools" / "audio_release_gate.py"
    candidates = tmp_path / "candidates"

    def invoke(*arguments: str) -> dict[str, object]:
        result = subprocess.run(
            [sys.executable, str(tool), *arguments],
            check=True,
            capture_output=True,
            text=True,
        )
        value = json.loads(result.stdout)
        assert isinstance(value, dict)
        return value

    built = invoke(
        "build",
        "--request",
        str(request_path),
        "--source-wav",
        str(source),
        "--output-root",
        str(candidates),
    )
    candidate = candidates / str(built["release_id"])
    verified = invoke("verify", "--candidate", str(candidate))
    assert verified == built

    rollback = invoke(
        "rollback",
        "--candidate",
        str(candidate),
        "--rollback-root",
        str(tmp_path / "rollback"),
    )
    custody = tmp_path / "rollback" / str(rollback["custody_directory"])
    verified_rollback = invoke("verify-rollback", "--candidate", str(custody))
    assert verified_rollback == rollback


def test_non_ascii_quality_digest_and_rollback_loader_guards(tmp_path: Path) -> None:
    """Non-ASCII quality digests and malformed rollback custody directories fail closed."""

    wav = _master()
    request = _request(wav)
    receipt = build_release_receipt(wav, request)
    non_ascii_quality = dict(receipt)
    non_ascii_quality["quality_report"] = dict(receipt["quality_report"])
    non_ascii_quality["quality_report"]["receipt_sha256"] = "\u00e9" * 64
    _rehash(non_ascii_quality)
    assert not verify_release_receipt(non_ascii_quality, wav)

    not_a_dir = tmp_path / "rollback-file"
    not_a_dir.write_text("x", encoding="utf-8")
    with pytest.raises(AudioReleaseViolation, match="regular directory"):
        load_rollback_candidate(not_a_dir)

    source = tmp_path / "source.wav"
    source.write_bytes(wav)
    candidate = write_release_candidate(source, request, tmp_path / "candidates")
    rollback = rollback_release_candidate(candidate, tmp_path / "rollback")
    custody = tmp_path / "rollback" / rollback["custody_directory"]

    (custody / "extra.txt").write_text("unexpected", encoding="utf-8")
    with pytest.raises(AudioReleaseViolation, match="missing or unexpected files"):
        load_rollback_candidate(custody)
    (custody / "extra.txt").unlink()

    master_copy = tmp_path / "external-master.wav"
    master_copy.write_bytes(wav)
    (custody / MASTER_FILENAME).unlink()
    (custody / MASTER_FILENAME).symlink_to(master_copy)
    with pytest.raises(AudioReleaseViolation, match="regular non-symlinks"):
        load_rollback_candidate(custody)
    (custody / MASTER_FILENAME).unlink()
    (custody / MASTER_FILENAME).write_bytes(wav)

    renamed = custody.with_name("wrong-custody-name")
    custody.rename(renamed)
    with pytest.raises(AudioReleaseViolation, match="verification failed"):
        load_rollback_candidate(renamed)
