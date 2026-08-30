# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Audiovisual film provenance tests
"""Exact containment, provenance, digest and unpublished-state verification."""

from __future__ import annotations

import json
from pathlib import Path
from typing import cast

import pytest

from fluctara.audiovisual.film_manifest import (
    FILM_MANIFEST_SCHEMA,
    REQUIRED_ROLES,
    AssetRecord,
    FilmManifestError,
    SourceRecord,
    VisualEnvelope,
    asset_record,
    sha256_file,
    verify_film_manifest,
    write_film_manifest,
)
from fluctara.audiovisual.film_timeline import four_oscillator_profile

COMMIT = "2a86b701ffddec852f7a809f16e9b3d3960c42be"


def _sources() -> tuple[SourceRecord, ...]:
    return (
        SourceRecord(
            source_id="source",
            source_class="procedural_source",
            path="src/example.py",
            sha256="a" * 64,
            rights_owner="Miroslav Šotek / Anulum",
            licence="owner-produced",
            status_label="MATHEMATICAL ILLUSTRATION",
        ),
    )


def _envelope(passed: bool = True) -> VisualEnvelope:
    return VisualEnvelope(
        frames_scanned=48,
        maximum_mean_luma_step=0.01,
        maximum_bright_area_step=0.01,
        maximum_saturated_red_share=0.0,
        passed=passed,
    )


def _package(tmp_path: Path) -> tuple[Path, tuple[AssetRecord, ...]]:
    package = tmp_path / "episode" / "v1"
    assets = []
    for index, role in enumerate(sorted(REQUIRED_ROLES)):
        path = package / "assets" / f"{role}.bin"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(f"asset-{index}".encode())
        assets.append(asset_record(package, role, path))
    return package, tuple(assets)


def _write_valid(tmp_path: Path, *, state: str = "offline_candidate_not_published") -> Path:
    package, assets = _package(tmp_path)
    return write_film_manifest(
        package,
        four_oscillator_profile(width=160, height=90, frame_rate=24, duration_s=2.0),
        assets,
        _sources(),
        _envelope(),
        repository_commit=COMMIT,
        release_date="2026-08-30",
        publication_state=state,
    )


def _read(path: Path) -> dict[str, object]:
    value = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(value, dict)
    return cast(dict[str, object], value)


def _rewrite(path: Path, payload: object) -> None:
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_sha_and_asset_record_bind_bytes_inside_package(tmp_path: Path) -> None:
    """Ordinary contained bytes receive a stable relative-path record."""

    package = tmp_path / "package"
    file = package / "nested" / "asset.bin"
    file.parent.mkdir(parents=True)
    file.write_bytes(b"exact")
    record = asset_record(package, "role", file)
    assert record.path == "nested/asset.bin"
    assert record.sha256 == sha256_file(file)
    assert record.byte_length == 5


def test_asset_record_refuses_missing_symlink_and_external_file(tmp_path: Path) -> None:
    """Manifest creation cannot smuggle absent or package-external objects."""

    package = tmp_path / "package"
    outside = tmp_path / "outside.bin"
    outside.write_bytes(b"outside")
    with pytest.raises(FilmManifestError):
        asset_record(package, "missing", package / "missing.bin")
    link = package / "link.bin"
    link.parent.mkdir(parents=True)
    link.symlink_to(outside)
    with pytest.raises(FilmManifestError):
        asset_record(package, "link", link)
    with pytest.raises(FilmManifestError):
        asset_record(package, "outside", outside)


def test_writer_refuses_incomplete_identity_and_provenance(tmp_path: Path) -> None:
    """A clock-free manifest still requires every release object and exact commit."""

    package, assets = _package(tmp_path)
    profile = four_oscillator_profile(width=160, height=90, frame_rate=24, duration_s=2.0)
    with pytest.raises(FilmManifestError):
        write_film_manifest(
            package,
            profile,
            assets=assets[:-1],
            sources=_sources(),
            visual_envelope=_envelope(),
            repository_commit=COMMIT,
            release_date="2026-08-30",
        )
    for commit in ("short", "g" * 40):
        with pytest.raises(FilmManifestError):
            write_film_manifest(
                package,
                profile,
                assets=assets,
                sources=_sources(),
                visual_envelope=_envelope(),
                repository_commit=commit,
                release_date="2026-08-30",
            )
    for release_date, publication_state in (("", "state"), ("date", "")):
        with pytest.raises(FilmManifestError):
            write_film_manifest(
                package,
                profile,
                assets,
                _sources(),
                _envelope(),
                repository_commit=COMMIT,
                release_date=release_date,
                publication_state=publication_state,
            )
    with pytest.raises(FilmManifestError):
        write_film_manifest(
            package,
            profile,
            assets=assets,
            sources=(),
            visual_envelope=_envelope(),
            repository_commit=COMMIT,
            release_date="2026-08-30",
        )


def test_writer_is_canonical_and_verifier_accepts_both_local_states(tmp_path: Path) -> None:
    """Candidates and explicit verification drafts verify without publication."""

    candidate = _write_valid(tmp_path / "candidate")
    first = candidate.read_bytes()
    package = candidate.parent.parent
    assets = tuple(
        asset_record(package, role, package / "assets" / f"{role}.bin")
        for role in sorted(REQUIRED_ROLES)
    )
    write_film_manifest(
        package,
        four_oscillator_profile(width=160, height=90, frame_rate=24, duration_s=2.0),
        assets,
        _sources(),
        _envelope(),
        repository_commit=COMMIT,
        release_date="2026-08-30",
    )
    assert candidate.read_bytes() == first
    assert verify_film_manifest(candidate)["schema"] == FILM_MANIFEST_SCHEMA
    draft = _write_valid(tmp_path / "draft", state="verification_draft_not_releasable")
    assert verify_film_manifest(draft)["publication_state"] == ("verification_draft_not_releasable")


def test_verifier_refuses_missing_invalid_and_wrong_schema(tmp_path: Path) -> None:
    """The verifier fails before trusting malformed top-level data."""

    with pytest.raises(FilmManifestError):
        verify_film_manifest(tmp_path / "missing.json")
    invalid = tmp_path / "invalid.json"
    invalid.write_text("{", encoding="utf-8")
    with pytest.raises(FilmManifestError):
        verify_film_manifest(invalid)
    for payload in cast(tuple[object, ...], ([], {"schema": "wrong"})):
        _rewrite(invalid, payload)
        with pytest.raises(FilmManifestError):
            verify_film_manifest(invalid)


def test_verifier_refuses_malformed_asset_collections(tmp_path: Path) -> None:
    """Asset lists, objects and scalar fields retain exact JSON types."""

    manifest = _write_valid(tmp_path)
    baseline = _read(manifest)
    for assets in ("not-a-list", ["not-an-object"]):
        payload = dict(baseline)
        payload["assets"] = assets
        _rewrite(manifest, payload)
        with pytest.raises(FilmManifestError):
            verify_film_manifest(manifest)
    raw_asset = cast(list[object], baseline["assets"])[0]
    assert isinstance(raw_asset, dict)
    bad_asset = cast(dict[str, object], dict(raw_asset))
    bad_asset["byte_length"] = "wrong"
    payload = dict(baseline)
    payload["assets"] = [bad_asset]
    _rewrite(manifest, payload)
    with pytest.raises(FilmManifestError):
        verify_film_manifest(manifest)


def test_verifier_refuses_escape_missing_size_and_digest_changes(tmp_path: Path) -> None:
    """Every manifest asset stays contained and byte-identical."""

    for mutation in ("escape", "missing", "size", "digest"):
        root = tmp_path / mutation
        manifest = _write_valid(root)
        payload = _read(manifest)
        assets = cast(list[dict[str, object]], payload["assets"])
        first = dict(assets[0])
        asset_path = manifest.parent.parent / cast(str, first["path"])
        if mutation == "escape":
            first["path"] = "../../../outside.bin"
        elif mutation == "missing":
            asset_path.unlink()
        elif mutation == "size":
            first["byte_length"] = cast(int, first["byte_length"]) + 1
        else:
            first["sha256"] = "0" * 64
        payload["assets"] = [first, *assets[1:]]
        _rewrite(manifest, payload)
        with pytest.raises(FilmManifestError):
            verify_film_manifest(manifest)


def test_verifier_refuses_missing_roles_sources_failed_envelope_and_state(
    tmp_path: Path,
) -> None:
    """Release-wide gates stay fail-closed after individual hashes pass."""

    baseline_path = _write_valid(tmp_path / "base")
    baseline = _read(baseline_path)
    mutations: list[tuple[str, object]] = [
        ("assets", cast(list[object], baseline["assets"])[:-1]),
        ("sources", "not-a-list"),
        ("sources", []),
        ("visual_envelope", "not-an-object"),
        ("visual_envelope", {"passed": False}),
        ("publication_state", "published"),
    ]
    for index, (field, value) in enumerate(mutations):
        manifest = _write_valid(tmp_path / str(index))
        payload = _read(manifest)
        payload[field] = value
        _rewrite(manifest, payload)
        with pytest.raises(FilmManifestError):
            verify_film_manifest(manifest)
