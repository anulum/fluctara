# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Programme Build Pipeline
"""Atomic offline programme builds over exact passport and release evidence."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any, cast

from pydantic import BaseModel, ValidationError

from fluctara.audio.release import (
    AudioReleaseViolation,
    load_release_candidate,
    verify_release_receipt,
)
from fluctara.claims.build import ClaimBuildAuthority, verify_programme_claims
from fluctara.claims.policy import ClaimPolicyViolation
from fluctara.contracts.programme_passport import (
    BuildGateResult,
    BuildOutput,
    ProgrammeAssetRole,
    ProgrammeBuildManifestV1,
    ProgrammePassportV1,
    ReleaseEvidenceReference,
    ReproducibilityMode,
    ReproducibilityReceipt,
    canonical_programme_build_json,
    project_public_passport,
    seal_programme_build_manifest,
    seal_reproducibility_receipt,
)

PASSPORT_FILENAME = "programme-passport.json"
MANIFEST_FILENAME = "programme-build-manifest.json"
PUBLIC_PROJECTION_FILENAME = "programme-passport-public.json"
RELEASE_EVIDENCE_DIRECTORY = "release-evidence"


class ProgrammeBuildViolation(ValueError):
    """A programme build input, output or evidence directory failed closed."""


def _json_bytes(value: object) -> bytes:
    payload = (
        value.model_dump(mode="json", by_alias=True) if isinstance(value, BaseModel) else value
    )
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode()


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _safe_file(root: Path, relative: str) -> Path:
    if root.is_symlink():
        raise ProgrammeBuildViolation("asset root cannot be a symlink")
    resolved_root = root.resolve(strict=True)
    if not resolved_root.is_dir():
        raise ProgrammeBuildViolation("asset root must be a directory")
    candidate = resolved_root / relative
    current = resolved_root
    for part in Path(relative).parts:
        current = current / part
        if current.is_symlink():
            raise ProgrammeBuildViolation("asset paths cannot contain symlinks")
    try:
        resolved = candidate.resolve(strict=True)
        resolved.relative_to(resolved_root)
    except (FileNotFoundError, ValueError) as exc:
        raise ProgrammeBuildViolation("asset path is missing or escapes its root") from exc
    if not resolved.is_file():
        raise ProgrammeBuildViolation("asset path must resolve to a regular file")
    return resolved


def _observe_outputs(passport: ProgrammePassportV1, root: Path) -> tuple[BuildOutput, ...]:
    outputs: list[BuildOutput] = []
    for asset in passport.assets:
        path = _safe_file(root, asset.filename)
        output = BuildOutput(
            asset_id=asset.asset_id,
            filename=asset.filename,
            artifact_sha256=_file_sha256(path),
            byte_length=path.stat().st_size,
        )
        if (
            output.artifact_sha256 != asset.artifact_sha256
            or output.byte_length != asset.byte_length
        ):
            raise ProgrammeBuildViolation(f"asset bytes do not match passport: {asset.asset_id}")
        outputs.append(output)
    return tuple(outputs)


def _inventory_digest(outputs: Sequence[BuildOutput]) -> str:
    payload = [item.model_dump(mode="json") for item in outputs]
    return hashlib.sha256(_json_bytes(payload)).hexdigest()


def _release_evidence(
    passport: ProgrammePassportV1,
    primary_root: Path,
    release_root: Path,
) -> tuple[tuple[ReleaseEvidenceReference, ...], dict[str, dict[str, Any]]]:
    references: list[ReleaseEvidenceReference] = []
    receipts: dict[str, dict[str, Any]] = {}
    for asset in passport.assets:
        if asset.role is not ProgrammeAssetRole.COMMERCIAL_AUDIO:
            continue
        release_id = cast(str, asset.release_id)
        try:
            receipt, candidate_bytes = load_release_candidate(release_root / release_id)
        except (AudioReleaseViolation, FileNotFoundError, OSError) as exc:
            raise ProgrammeBuildViolation(
                f"release evidence failed for asset: {asset.asset_id}"
            ) from exc
        primary_bytes = _safe_file(primary_root, asset.filename).read_bytes()
        expected_links = {
            "release_id": release_id,
            "programme_id": passport.programme_id,
            "programme_version": passport.programme_version,
            "asset_id": asset.asset_id,
            "passport_sha256": passport.passport_sha256,
        }
        if candidate_bytes != primary_bytes or any(
            receipt.get(key) != value for key, value in expected_links.items()
        ):
            raise ProgrammeBuildViolation("release receipt does not match programme asset")
        digest = cast(str, receipt["release_receipt_sha256"])
        receipt_filename = f"{RELEASE_EVIDENCE_DIRECTORY}/{asset.asset_id}.json"
        references.append(
            ReleaseEvidenceReference(
                asset_id=asset.asset_id,
                release_id=release_id,
                passport_sha256=passport.passport_sha256,
                receipt_filename=receipt_filename,
                release_receipt_sha256=digest,
            )
        )
        receipts[receipt_filename] = receipt
    return tuple(references), receipts


def _reproducibility(
    passport: ProgrammePassportV1,
    primary_outputs: tuple[BuildOutput, ...],
    confirmation_root: Path | None,
) -> ReproducibilityReceipt:
    primary_digest = _inventory_digest(primary_outputs)
    if passport.reproducibility_mode is ReproducibilityMode.DETERMINISTIC_REBUILD:
        if confirmation_root is None:
            raise ProgrammeBuildViolation("deterministic build requires a confirmation root")
        confirmation = _observe_outputs(passport, confirmation_root)
        confirmation_digest = _inventory_digest(confirmation)
        return seal_reproducibility_receipt(
            {
                "mode": passport.reproducibility_mode,
                "primary_inventory_sha256": primary_digest,
                "confirmation_inventory_sha256": confirmation_digest,
                "retained_source_ids": (),
            }
        )
    if confirmation_root is not None:
        raise ProgrammeBuildViolation("retained-source build cannot claim a confirmation root")
    retained = tuple(sorted(item.source_id for item in passport.sources if item.retained))
    return seal_reproducibility_receipt(
        {
            "mode": passport.reproducibility_mode,
            "primary_inventory_sha256": primary_digest,
            "confirmation_inventory_sha256": None,
            "retained_source_ids": retained,
        }
    )


def _write_file(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    with path.open("rb") as handle:
        os.fsync(handle.fileno())


def build_programme_candidate(
    *,
    build_id: str,
    built_at: datetime,
    passport: ProgrammePassportV1,
    primary_root: Path,
    confirmation_root: Path | None,
    release_root: Path,
    gate_results: Sequence[BuildGateResult],
    output_root: Path,
    previous_build_manifest_sha256: str | None = None,
    claim_authority: ClaimBuildAuthority | None = None,
) -> Path:
    """Atomically write and re-verify one complete local programme candidate."""

    if PurePosixPath(build_id).name != build_id:
        raise ProgrammeBuildViolation("build_id must be a single safe directory component")
    try:
        verify_programme_claims(passport.claim_states, claim_authority)
    except ClaimPolicyViolation as exc:
        raise ProgrammeBuildViolation("programme claim authority failed closed") from exc
    primary_outputs = _observe_outputs(passport, primary_root)
    reproducibility = _reproducibility(passport, primary_outputs, confirmation_root)
    release_references, release_receipts = _release_evidence(
        passport,
        primary_root,
        release_root,
    )
    public_projection = project_public_passport(passport)
    try:
        manifest = seal_programme_build_manifest(
            {
                "build_id": build_id,
                "built_at": built_at,
                "passport": passport,
                "outputs": primary_outputs,
                "reproducibility": reproducibility,
                "release_evidence": release_references,
                "gate_results": tuple(sorted(gate_results, key=lambda item: item.gate_id)),
                "public_projection": public_projection,
                "previous_build_manifest_sha256": previous_build_manifest_sha256,
            }
        )
    except ValidationError as exc:
        raise ProgrammeBuildViolation("completed build manifest failed closed") from exc
    root = output_root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    destination = root / build_id
    if destination.exists():
        raise ProgrammeBuildViolation("programme build destination already exists")
    temporary = Path(tempfile.mkdtemp(prefix=f".{build_id}.", dir=root))
    try:
        for asset in passport.assets:
            source = _safe_file(primary_root, asset.filename)
            target = temporary / asset.filename
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            with target.open("rb") as handle:
                os.fsync(handle.fileno())
        _write_file(
            temporary / PASSPORT_FILENAME,
            canonical_programme_build_json(passport).encode() + b"\n",
        )
        _write_file(
            temporary / PUBLIC_PROJECTION_FILENAME,
            canonical_programme_build_json(public_projection).encode() + b"\n",
        )
        for filename, receipt in release_receipts.items():
            _write_file(temporary / filename, _json_bytes(receipt) + b"\n")
        _write_file(
            temporary / MANIFEST_FILENAME,
            canonical_programme_build_json(manifest).encode() + b"\n",
        )
        load_programme_candidate(temporary)
        temporary.rename(destination)
    except Exception:
        shutil.rmtree(temporary, ignore_errors=True)
        raise
    return destination


def load_programme_candidate(candidate_dir: Path) -> ProgrammeBuildManifestV1:
    """Load and verify an exact programme candidate directory and every byte."""

    if candidate_dir.is_symlink():
        raise ProgrammeBuildViolation("programme candidate cannot be a symlink")
    try:
        candidate = candidate_dir.resolve(strict=True)
    except FileNotFoundError as exc:
        raise ProgrammeBuildViolation("programme candidate is missing") from exc
    if not candidate.is_dir():
        raise ProgrammeBuildViolation("programme candidate must be a directory")
    for path in candidate.rglob("*"):
        if path.is_symlink():
            raise ProgrammeBuildViolation("programme candidate cannot contain symlinks")
    try:
        passport = ProgrammePassportV1.model_validate_json(
            _safe_file(candidate, PASSPORT_FILENAME).read_bytes()
        )
        public = project_public_passport(passport)
        public_file = type(public).model_validate_json(
            _safe_file(candidate, PUBLIC_PROJECTION_FILENAME).read_bytes()
        )
        manifest = ProgrammeBuildManifestV1.model_validate_json(
            _safe_file(candidate, MANIFEST_FILENAME).read_bytes()
        )
    except (ValidationError, OSError, ValueError) as exc:
        raise ProgrammeBuildViolation("programme candidate metadata is invalid") from exc
    if (
        public_file != public
        or manifest.passport != passport
        or manifest.public_projection != public
    ):
        raise ProgrammeBuildViolation("programme candidate metadata projections disagree")
    _observe_outputs(passport, candidate)
    expected_files = {
        PASSPORT_FILENAME,
        PUBLIC_PROJECTION_FILENAME,
        MANIFEST_FILENAME,
        *(item.filename for item in passport.assets),
        *(item.receipt_filename for item in manifest.release_evidence),
    }
    actual_files = {
        path.relative_to(candidate).as_posix() for path in candidate.rglob("*") if path.is_file()
    }
    if actual_files != expected_files:
        raise ProgrammeBuildViolation("programme candidate has missing or unexpected files")
    asset_by_id = {item.asset_id: item for item in passport.assets}
    for reference in manifest.release_evidence:
        try:
            receipt = json.loads(_safe_file(candidate, reference.receipt_filename).read_text())
        except (json.JSONDecodeError, OSError) as exc:
            raise ProgrammeBuildViolation("release evidence is unreadable") from exc
        asset = asset_by_id[reference.asset_id]
        asset_bytes = _safe_file(candidate, asset.filename).read_bytes()
        if (
            not isinstance(receipt, dict)
            or receipt.get("release_receipt_sha256") != reference.release_receipt_sha256
        ):
            raise ProgrammeBuildViolation("release evidence digest mismatch")
        if not verify_release_receipt(receipt, asset_bytes):
            raise ProgrammeBuildViolation("release evidence verification failed")
    return manifest


__all__ = [
    "MANIFEST_FILENAME",
    "PASSPORT_FILENAME",
    "PUBLIC_PROJECTION_FILENAME",
    "RELEASE_EVIDENCE_DIRECTORY",
    "ProgrammeBuildViolation",
    "build_programme_candidate",
    "load_programme_candidate",
]
