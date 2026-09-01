# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Paid custody staging tests
"""That a paid object is where delivery looks, and is what it claims to be.

The delivery service re-verifies length and digest on every download, so the
worst outcome here is not a served-wrong-file — it is a file that cannot be
served at all, discovered by a buyer. These pin the layout and the descriptions
so that is found in a test instead.
"""

from __future__ import annotations

import hashlib
import json
import tempfile
from pathlib import Path
from typing import Any

import pytest
from tools.stage_release_custody import (
    ASSETS_PATH,
    FORMATS,
    MANIFEST_PATH,
    VIDEO_MANIFEST_PATH,
    CustodyError,
    custody_path,
    passports,
    place,
)

ROOT = Path(__file__).resolve().parents[2]


def manifest() -> dict[str, Any]:
    """Return the committed release manifest."""

    loaded: dict[str, Any] = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    return loaded


def video_manifest() -> dict[str, Any]:
    """Return the committed paid-video manifest."""

    loaded: dict[str, Any] = json.loads(VIDEO_MANIFEST_PATH.read_text(encoding="utf-8"))
    return loaded


# --- the layout the delivery service actually resolves ------------------------


def test_custody_path_is_the_digest_fanned_out_by_its_first_two_characters() -> None:
    """Not a convention — it is what ``Delivery._verified_path`` computes."""

    digest = "a" * 64
    assert custody_path(Path("/srv/assets"), digest) == Path("/srv/assets/aa") / digest


def test_the_store_is_addressed_by_content_so_a_swapped_file_cannot_be_served() -> None:
    """A named store serves a wrong file under a right name without complaint.

    Here the path *is* the digest and the digest is checked again at read time,
    so the failure mode is an object that cannot be served rather than one that
    is served wrongly.
    """

    for entry in passports(manifest(), video_manifest()):
        assert custody_path(Path("/r"), entry["artifact_sha256"]).name == entry["artifact_sha256"]


# --- the passports describe what the contract allows -------------------------


def test_every_delivered_object_has_a_passport() -> None:
    entries = passports(manifest(), video_manifest())
    assert len(entries) == 60, "fifteen sessions in three audio formats plus video"
    assert len({e["asset_id"] for e in entries}) == 60, "asset ids must be unique"


def test_a_source_master_carries_no_codec_and_a_variant_must() -> None:
    """``ProgrammeAssetCreate`` requires exactly this and rejects the reverse."""

    for entry in passports(manifest(), video_manifest()):
        if entry["role"] == "source_master":
            assert "codec" not in entry, entry["asset_id"]
        else:
            assert entry["role"] == "encoded_variant"
            assert entry.get("codec"), entry["asset_id"]


def test_the_wav_is_the_master_and_the_other_two_are_variants() -> None:
    assert FORMATS["wav_48000_24"]["role"] == "source_master"
    assert FORMATS["flac_48000_24"]["role"] == "encoded_variant"
    assert FORMATS["mp3_320_cbr"]["role"] == "encoded_variant"
    assert FORMATS["mp4_1080p30"]["role"] == "encoded_variant"


def test_media_types_are_the_ones_a_browser_will_be_told() -> None:
    assert FORMATS["wav_48000_24"]["media_type"] == "audio/wav"
    assert FORMATS["flac_48000_24"]["media_type"] == "audio/flac"
    assert FORMATS["mp3_320_cbr"]["media_type"] == "audio/mpeg"
    assert FORMATS["mp4_1080p30"]["media_type"] == "video/mp4"


def test_an_unknown_format_is_refused_rather_than_given_a_default() -> None:
    """A guessed media type or role would be published as though it were known."""

    broken = manifest()
    broken["releases"][0]["formats"]["ogg_vorbis"] = {
        "file": "x.ogg",
        "bytes": 1,
        "sha256": "b" * 64,
    }
    with pytest.raises(CustodyError, match="unknown format"):
        passports(broken)


def test_the_passport_digest_and_length_come_from_the_build_not_from_disk() -> None:
    """The identity was measured when the audio was made; this only re-checks it."""

    entries = {e["asset_id"]: e for e in passports(manifest(), video_manifest())}
    releases = [*manifest()["releases"], *video_manifest()["videos"]]
    for release in releases:
        for format_id, record in release["formats"].items():
            entry = entries[f"{release['slug']}-{format_id}"]
            assert entry["artifact_sha256"] == record["sha256"]
            assert entry["byte_length"] == record["bytes"]


# --- placing is idempotent and does not duplicate twelve gigabytes ------------


def test_placing_the_same_object_twice_does_not_copy_it_again(tmp_path: Path) -> None:
    source = tmp_path / "object.bin"
    source.write_bytes(b"paid bytes")
    target = tmp_path / "custody" / "ab" / "cd"

    assert place(source, target) in {"linked", "copied"}
    assert place(source, target) == "present"
    assert target.read_bytes() == b"paid bytes"


def test_a_placed_object_is_the_same_bytes_rather_than_a_copy_that_can_drift(
    tmp_path: Path,
) -> None:
    """Hard-linked on one filesystem: the same 12.5 GB is not stored twice."""

    source = tmp_path / "object.bin"
    source.write_bytes(b"paid bytes")
    target = tmp_path / "custody" / "ab" / "cd"
    if place(source, target) == "linked":
        assert source.stat().st_ino == target.stat().st_ino
    assert (
        hashlib.sha256(target.read_bytes()).hexdigest() == hashlib.sha256(b"paid bytes").hexdigest()
    )


def test_cross_filesystem_custody_streams_a_real_copy(tmp_path: Path) -> None:
    """Exercise the Linux EXDEV boundary without holding the asset in memory."""

    source = tmp_path / "object.bin"
    source.write_bytes(b"paid bytes")
    with tempfile.TemporaryDirectory(prefix="fluctara-custody-", dir="/dev/shm") as raw:
        target = Path(raw) / "ab" / "cd"
        assert source.stat().st_dev != Path(raw).stat().st_dev
        assert place(source, target) == "copied"
        assert target.read_bytes() == b"paid bytes"


# --- and the committed description matches the committed manifest -------------


def test_the_committed_asset_file_matches_the_committed_manifest() -> None:
    """Two records of one release are two chances to drift, so bind them."""

    committed = json.loads(ASSETS_PATH.read_text(encoding="utf-8"))["assets"]
    assert committed == passports(manifest(), video_manifest())
