# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Commercial Audio Release Gate
"""Deterministic, fail-closed commercial-audio candidate gate.

The gate packages an already mastered WAVE only after the Audio Quality Kernel
passes and the exact decoded/container/config hashes match an approved master
reference. It creates a candidate, never a publication or sale. Listening,
hearing safety, efficacy and EBU conformance remain separate evidence gates.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import platform
import re
import shutil
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Final, Literal, Self

import numpy as np

from fluctara.audio.quality import (
    QUALITY_ALGORITHM,
    AudioQualityViolation,
    QualityConfig,
    analyze_wav_quality,
    require_quality,
    verify_quality_receipt,
)

RELEASE_REQUEST_SCHEMA: Final = "fluctara.audio-release-request.v1"
RELEASE_RECEIPT_SCHEMA: Final = "fluctara.audio-release-receipt.v1"
ROLLBACK_RECEIPT_SCHEMA: Final = "fluctara.audio-release-rollback.v1"
MASTER_FILENAME: Final = "master.wav"
RECEIPT_FILENAME: Final = "release-receipt.json"
ROLLBACK_RECEIPT_FILENAME: Final = "rollback-receipt.json"
_RELEASE_STATE: Final = "candidate_not_published"
_ROLLBACK_POLICY: Final = "verified-candidate-move-no-delete-v1"
_AUTHORITY: Final = (
    "objective candidate evidence only; not publication, sale, listening, "
    "hearing-safety, efficacy, or EBU-conformance approval"
)
_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,95}$")
_DIGEST = re.compile(r"^[a-f0-9]{64}$")
_ORIGINS = frozenset({"generated", "manual_upload", "ui_upload", "migration"})


class AudioReleaseViolation(ValueError):
    """A candidate, approved reference, receipt, or rollback failed closed."""


def _canonical(value: object) -> bytes:
    """Encode release data as sorted compact JSON and reject non-finite numbers."""
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode()


def _digest(value: object) -> str:
    """Hash the canonical release representation with SHA-256."""
    return hashlib.sha256(_canonical(value)).hexdigest()


def _require_identifier(value: str, field: str) -> None:
    """Require a bounded identifier matching the release naming rules."""
    if not isinstance(value, str) or not _IDENTIFIER.fullmatch(value):
        raise AudioReleaseViolation(f"{field} must be a bounded identifier")


def _require_digest(value: str, field: str) -> None:
    """Require a lowercase hexadecimal SHA-256 digest for the named field."""
    if not isinstance(value, str) or not _DIGEST.fullmatch(value):
        raise AudioReleaseViolation(f"{field} must be a lowercase SHA-256 digest")


@dataclass(frozen=True)
class ApprovedMasterReference:
    """Exact externally approved master identity required by every source path."""

    reference_id: str
    source_container_sha256: str
    audio_sha256: str
    configuration_sha256: str

    def validate(self) -> None:
        """Reject incomplete or malformed reference identities."""
        _require_identifier(self.reference_id, "reference_id")
        _require_digest(self.source_container_sha256, "source_container_sha256")
        _require_digest(self.audio_sha256, "audio_sha256")
        _require_digest(self.configuration_sha256, "configuration_sha256")


@dataclass(frozen=True)
class AudioReleaseRequest:
    """Closed v1 request binding commercial metadata to one approved master."""

    release_id: str
    programme_id: str
    programme_version: str
    asset_id: str
    asset_version: str
    source_origin: Literal["generated", "manual_upload", "ui_upload", "migration"]
    commercial_tier: str
    passport_sha256: str
    quality_config: QualityConfig
    approved_master: ApprovedMasterReference
    boundaries: tuple[int, ...] = ()
    prior_release_receipt_sha256: str | None = None
    schema_version: Literal["fluctara.audio-release-request.v1"] = RELEASE_REQUEST_SCHEMA

    def validate(self) -> None:
        """Validate identifiers, hashes and quality configuration without tier bypass."""
        if self.schema_version != RELEASE_REQUEST_SCHEMA:
            raise AudioReleaseViolation("unsupported audio release request schema")
        for field in (
            "release_id",
            "programme_id",
            "programme_version",
            "asset_id",
            "asset_version",
            "commercial_tier",
        ):
            _require_identifier(str(getattr(self, field)), field)
        if self.source_origin not in _ORIGINS:
            raise AudioReleaseViolation("unsupported source_origin")
        _require_digest(self.passport_sha256, "passport_sha256")
        if self.prior_release_receipt_sha256 is not None:
            _require_digest(self.prior_release_receipt_sha256, "prior_release_receipt_sha256")
        if tuple(sorted(set(self.boundaries))) != self.boundaries or any(
            not isinstance(boundary, int) or isinstance(boundary, bool) or boundary < 2
            for boundary in self.boundaries
        ):
            raise AudioReleaseViolation("boundaries must be unique ascending frame integers")
        self.quality_config.validate()
        self.approved_master.validate()

    def to_wire(self) -> dict[str, Any]:
        """Return the deterministic request projection used for hashing."""
        return {
            "schema_version": self.schema_version,
            "release_id": self.release_id,
            "programme_id": self.programme_id,
            "programme_version": self.programme_version,
            "asset_id": self.asset_id,
            "asset_version": self.asset_version,
            "source_origin": self.source_origin,
            "commercial_tier": self.commercial_tier,
            "passport_sha256": self.passport_sha256,
            "quality_config": asdict(self.quality_config),
            "approved_master": asdict(self.approved_master),
            "boundaries": list(self.boundaries),
            "prior_release_receipt_sha256": self.prior_release_receipt_sha256,
        }

    @classmethod
    def from_wire(cls, value: dict[str, Any]) -> Self:
        """Parse a closed JSON request; unknown or missing keys fail closed."""
        allowed = {
            "schema_version",
            "release_id",
            "programme_id",
            "programme_version",
            "asset_id",
            "asset_version",
            "source_origin",
            "commercial_tier",
            "passport_sha256",
            "quality_config",
            "approved_master",
            "boundaries",
            "prior_release_receipt_sha256",
        }
        if set(value) != allowed:
            raise AudioReleaseViolation("release request fields do not match v1 schema")
        try:
            quality = QualityConfig(**value["quality_config"])
            reference = ApprovedMasterReference(**value["approved_master"])
            request = cls(
                schema_version=value["schema_version"],
                release_id=value["release_id"],
                programme_id=value["programme_id"],
                programme_version=value["programme_version"],
                asset_id=value["asset_id"],
                asset_version=value["asset_version"],
                source_origin=value["source_origin"],
                commercial_tier=value["commercial_tier"],
                passport_sha256=value["passport_sha256"],
                quality_config=quality,
                approved_master=reference,
                boundaries=tuple(value["boundaries"]),
                prior_release_receipt_sha256=value["prior_release_receipt_sha256"],
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise AudioReleaseViolation("release request contains invalid values") from exc
        request.validate()
        return request


def _file_sha256(path: Path) -> str:
    """Compute a file’s SHA-256 digest incrementally from binary blocks."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def release_toolchain() -> dict[str, Any]:
    """Return hash-bound versions of the exact gate and quality-kernel sources."""
    release_source = Path(__file__).resolve()
    quality_source = release_source.with_name("quality.py")
    core = {
        "release_gate_sha256": _file_sha256(release_source),
        "quality_kernel_sha256": _file_sha256(quality_source),
        "quality_algorithm": QUALITY_ALGORITHM,
        "python": platform.python_version(),
        "numpy": np.__version__,
    }
    return core | {"toolchain_sha256": _digest(core)}


def build_release_receipt(wav_bytes: bytes, request: AudioReleaseRequest) -> dict[str, Any]:
    """Gate exact WAVE bytes and return a deterministic candidate-only receipt."""
    request.validate()
    report = analyze_wav_quality(wav_bytes, request.quality_config, boundaries=request.boundaries)
    try:
        require_quality(report)
    except AudioQualityViolation as exc:
        raise AudioReleaseViolation(str(exc)) from exc
    reference = request.approved_master
    observed = {
        "source_container_sha256": report["source_container_sha256"],
        "audio_sha256": report["audio_sha256"],
        "configuration_sha256": report["configuration_sha256"],
    }
    expected = {
        "source_container_sha256": reference.source_container_sha256,
        "audio_sha256": reference.audio_sha256,
        "configuration_sha256": reference.configuration_sha256,
    }
    if observed != expected:
        mismatches = sorted(key for key in expected if expected[key] != observed[key])
        raise AudioReleaseViolation(
            f"candidate does not match approved master: {', '.join(mismatches)}"
        )
    core = {
        "schema_version": RELEASE_RECEIPT_SCHEMA,
        "release_state": _RELEASE_STATE,
        "release_id": request.release_id,
        "programme_id": request.programme_id,
        "programme_version": request.programme_version,
        "asset_id": request.asset_id,
        "asset_version": request.asset_version,
        "source_origin": request.source_origin,
        "commercial_tier": request.commercial_tier,
        "passport_sha256": request.passport_sha256,
        "release_request": request.to_wire(),
        "request_sha256": _digest(request.to_wire()),
        "approved_master": asdict(reference),
        "quality_report": report,
        "quality_receipt_sha256": report["receipt_sha256"],
        "toolchain": release_toolchain(),
        "artifact": {
            "filename": MASTER_FILENAME,
            "sha256": hashlib.sha256(wav_bytes).hexdigest(),
            "bytes": len(wav_bytes),
        },
        "prior_release_receipt_sha256": request.prior_release_receipt_sha256,
        "rollback_policy": _ROLLBACK_POLICY,
        "authority": _AUTHORITY,
    }
    return core | {"release_receipt_sha256": _digest(core)}


def verify_release_receipt(receipt: dict[str, Any], wav_bytes: bytes | None = None) -> bool:
    """Verify receipt, embedded quality evidence, tool hash and optional artifact bytes."""
    expected_fields = {
        "schema_version",
        "release_state",
        "release_id",
        "programme_id",
        "programme_version",
        "asset_id",
        "asset_version",
        "source_origin",
        "commercial_tier",
        "passport_sha256",
        "release_request",
        "request_sha256",
        "approved_master",
        "quality_report",
        "quality_receipt_sha256",
        "toolchain",
        "artifact",
        "prior_release_receipt_sha256",
        "rollback_policy",
        "authority",
        "release_receipt_sha256",
    }
    digest = receipt.get("release_receipt_sha256")
    if (
        set(receipt) != expected_fields
        or receipt.get("schema_version") != RELEASE_RECEIPT_SCHEMA
        or receipt.get("release_state") != _RELEASE_STATE
        or receipt.get("rollback_policy") != _ROLLBACK_POLICY
        or receipt.get("authority") != _AUTHORITY
        or not isinstance(digest, str)
        or not _DIGEST.fullmatch(digest)
    ):
        return False
    core = dict(receipt)
    core.pop("release_receipt_sha256", None)
    try:
        expected_digest = _digest(core)
    except TypeError, ValueError:
        return False
    if not hmac.compare_digest(digest, expected_digest):
        return False
    quality = receipt.get("quality_report")
    toolchain = receipt.get("toolchain")
    artifact = receipt.get("artifact")
    request_wire = receipt.get("release_request")
    if not isinstance(quality, dict):
        return False
    try:
        quality_valid = verify_quality_receipt(quality)
    except KeyError, TypeError, ValueError:
        quality_valid = False
    if not quality_valid:
        return False
    if not isinstance(request_wire, dict):
        return False
    try:
        request = AudioReleaseRequest.from_wire(request_wire)
    except AudioReleaseViolation, AttributeError, TypeError:
        return False
    request_links = {
        "release_id": request.release_id,
        "programme_id": request.programme_id,
        "programme_version": request.programme_version,
        "asset_id": request.asset_id,
        "asset_version": request.asset_version,
        "source_origin": request.source_origin,
        "commercial_tier": request.commercial_tier,
        "passport_sha256": request.passport_sha256,
        "approved_master": asdict(request.approved_master),
        "prior_release_receipt_sha256": request.prior_release_receipt_sha256,
    }
    if any(receipt.get(key) != value for key, value in request_links.items()):
        return False
    if receipt.get("request_sha256") != _digest(request_wire):
        return False
    try:
        current_toolchain = release_toolchain()
    except OSError:
        return False
    if not isinstance(toolchain, dict) or toolchain != current_toolchain:
        return False
    if not isinstance(artifact, dict) or artifact.get("filename") != MASTER_FILENAME:
        return False
    approved = request.approved_master
    if (
        receipt.get("quality_receipt_sha256") != quality.get("receipt_sha256")
        or quality.get("source_container_sha256") != approved.source_container_sha256
        or quality.get("audio_sha256") != approved.audio_sha256
        or quality.get("configuration_sha256") != approved.configuration_sha256
        or artifact.get("sha256") != quality.get("source_container_sha256")
        or not isinstance(artifact.get("bytes"), int)
        or isinstance(artifact.get("bytes"), bool)
        or artifact["bytes"] <= 0
    ):
        return False
    return not (
        wav_bytes is not None
        and (
            artifact.get("sha256") != hashlib.sha256(wav_bytes).hexdigest()
            or artifact.get("bytes") != len(wav_bytes)
        )
    )


def write_release_candidate(
    source_wav: Path, request: AudioReleaseRequest, output_root: Path
) -> Path:
    """Atomically create one verified candidate directory without overwriting."""
    request.validate()
    if source_wav.is_symlink():
        raise AudioReleaseViolation("source WAVE must be a regular non-symlink file")
    source = source_wav.resolve(strict=True)
    if not source.is_file():
        raise AudioReleaseViolation("source WAVE must be a regular non-symlink file")
    root = output_root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    destination = root / request.release_id
    if destination.exists():
        raise AudioReleaseViolation("release candidate already exists")
    wav_bytes = source.read_bytes()
    receipt = build_release_receipt(wav_bytes, request)
    temporary = Path(tempfile.mkdtemp(prefix=f".{request.release_id}.", dir=root))
    try:
        (temporary / MASTER_FILENAME).write_bytes(wav_bytes)
        (temporary / RECEIPT_FILENAME).write_bytes(_canonical(receipt) + b"\n")
        for path in temporary.iterdir():
            with path.open("rb") as handle:
                os.fsync(handle.fileno())
        temporary.rename(destination)
    except Exception:
        shutil.rmtree(temporary, ignore_errors=True)
        raise
    return destination


def load_release_candidate(candidate_dir: Path) -> tuple[dict[str, Any], bytes]:
    """Load and verify an exact two-file candidate directory."""
    if candidate_dir.is_symlink():
        raise AudioReleaseViolation("candidate must be a regular directory")
    candidate = candidate_dir.resolve(strict=True)
    if not candidate.is_dir():
        raise AudioReleaseViolation("candidate must be a regular directory")
    if {path.name for path in candidate.iterdir()} != {MASTER_FILENAME, RECEIPT_FILENAME}:
        raise AudioReleaseViolation("candidate directory has missing or unexpected files")
    master = candidate / MASTER_FILENAME
    receipt_path = candidate / RECEIPT_FILENAME
    if master.is_symlink() or receipt_path.is_symlink():
        raise AudioReleaseViolation("candidate files cannot be symlinks")
    try:
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        raise AudioReleaseViolation("candidate receipt is unreadable") from exc
    if not isinstance(receipt, dict) or not verify_release_receipt(receipt, master.read_bytes()):
        raise AudioReleaseViolation("candidate receipt or artifact verification failed")
    if candidate.name != receipt.get("release_id"):
        raise AudioReleaseViolation("candidate directory does not match release_id")
    return receipt, master.read_bytes()


def verify_rollback_receipt(
    rollback: dict[str, Any], release_receipt: dict[str, Any] | None = None
) -> bool:
    """Verify a no-delete rollback receipt and its optional release link."""
    expected_fields = {
        "schema_version",
        "release_id",
        "release_receipt_sha256",
        "state",
        "custody_directory",
        "deleted",
        "rollback_receipt_sha256",
    }
    digest = rollback.get("rollback_receipt_sha256")
    release_id = rollback.get("release_id")
    release_digest = rollback.get("release_receipt_sha256")
    custody = rollback.get("custody_directory")
    if (
        set(rollback) != expected_fields
        or rollback.get("schema_version") != ROLLBACK_RECEIPT_SCHEMA
        or rollback.get("state") != "candidate_withdrawn_recoverable"
        or rollback.get("deleted") is not False
        or not isinstance(digest, str)
        or not isinstance(release_id, str)
        or not isinstance(release_digest, str)
        or not isinstance(custody, str)
    ):
        return False
    try:
        _require_identifier(release_id, "release_id")
        _require_digest(release_digest, "release_receipt_sha256")
        _require_digest(digest, "rollback_receipt_sha256")
    except AudioReleaseViolation:
        return False
    if custody != f"{release_id}.{release_digest[:16]}":
        return False
    core = dict(rollback)
    core.pop("rollback_receipt_sha256")
    if not hmac.compare_digest(digest, _digest(core)):
        return False
    return release_receipt is None or (
        verify_release_receipt(release_receipt)
        and release_receipt.get("release_id") == release_id
        and release_receipt.get("release_receipt_sha256") == release_digest
    )


def load_rollback_candidate(candidate_dir: Path) -> tuple[dict[str, Any], dict[str, Any], bytes]:
    """Load a withdrawn candidate whose original bytes remain recoverable."""
    if candidate_dir.is_symlink():
        raise AudioReleaseViolation("rollback candidate must be a regular directory")
    candidate = candidate_dir.resolve(strict=True)
    if not candidate.is_dir():
        raise AudioReleaseViolation("rollback candidate must be a regular directory")
    expected = {MASTER_FILENAME, RECEIPT_FILENAME, ROLLBACK_RECEIPT_FILENAME}
    if {path.name for path in candidate.iterdir()} != expected:
        raise AudioReleaseViolation("rollback candidate has missing or unexpected files")
    paths = {name: candidate / name for name in expected}
    if any(path.is_symlink() or not path.is_file() for path in paths.values()):
        raise AudioReleaseViolation("rollback candidate files must be regular non-symlinks")
    try:
        release_receipt = json.loads(paths[RECEIPT_FILENAME].read_text(encoding="utf-8"))
        rollback_receipt = json.loads(paths[ROLLBACK_RECEIPT_FILENAME].read_text(encoding="utf-8"))
        wav_bytes = paths[MASTER_FILENAME].read_bytes()
    except (json.JSONDecodeError, OSError) as exc:
        raise AudioReleaseViolation("rollback candidate evidence is unreadable") from exc
    if (
        not isinstance(release_receipt, dict)
        or not isinstance(rollback_receipt, dict)
        or not verify_release_receipt(release_receipt, wav_bytes)
        or not verify_rollback_receipt(rollback_receipt, release_receipt)
        or candidate.name != rollback_receipt.get("custody_directory")
    ):
        raise AudioReleaseViolation("rollback candidate verification failed")
    return rollback_receipt, release_receipt, wav_bytes


def rollback_release_candidate(candidate_dir: Path, rollback_root: Path) -> dict[str, Any]:
    """Move a verified candidate into recoverable rollback custody without deletion."""
    receipt, _ = load_release_candidate(candidate_dir)
    root = rollback_root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    destination = root / f"{receipt['release_id']}.{receipt['release_receipt_sha256'][:16]}"
    if destination.exists():
        raise AudioReleaseViolation("rollback destination already exists")
    shutil.move(str(candidate_dir.resolve()), destination)
    core = {
        "schema_version": ROLLBACK_RECEIPT_SCHEMA,
        "release_id": receipt["release_id"],
        "release_receipt_sha256": receipt["release_receipt_sha256"],
        "state": "candidate_withdrawn_recoverable",
        "custody_directory": destination.name,
        "deleted": False,
    }
    rollback = core | {"rollback_receipt_sha256": _digest(core)}
    (destination / ROLLBACK_RECEIPT_FILENAME).write_bytes(_canonical(rollback) + b"\n")
    load_rollback_candidate(destination)
    return rollback
