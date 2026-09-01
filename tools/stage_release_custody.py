#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Place rendered releases into digest-addressed paid custody.
"""Put the rendered sessions where paid delivery can find them, and describe them.

The delivery service resolves a paid object as ``<root>/<first two characters of
the digest>/<digest>`` and re-verifies length and digest on every download before
a byte is served. That is the shape this tool writes, and it is the reason the
build manifest is the input: the digests were measured when the audio was made,
so nothing here computes an identity for a file, it only checks that the file on
disk still has the identity the manifest recorded.

**Why the store is content-addressed rather than named.** A named store makes
delivery depend on a filename staying correct forever, and a wrong file under a
right name is served without complaint. Under this layout a corrupted or swapped
object cannot be served at all: the path *is* the digest, and the digest is
checked again at read time.

**Hard links by default.** The release staging directory and the custody root are
normally on one filesystem, so the audio and video shelf does not need a second
copy. A hard link is also the honest representation — these are the same bytes,
not a duplicate that could drift. Where the two are on different filesystems the
tool streams a copy instead and says so; it never holds a multi-gigabyte asset in
workstation memory.

This writes ``operations/catalogue/offer_assets.json``: one passport per object,
in the shape ``ProgrammeAssetCreate`` takes, so registering them is a load rather
than a transcription. The WAV is the ``source_master``; FLAC, MP3, and the
H.264/AAC MP4 are ``encoded_variant`` objects and carry their codecs, which the
contract requires of one role and forbids of the other.

**This tool does not sell anything.** It places bytes and describes them. What a
buyer may reach is decided by entitlements, and nothing here grants one.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

MANIFEST_PATH = REPO / "operations/catalogue/offer_releases.json"
VIDEO_MANIFEST_PATH = REPO / "operations/catalogue/offer_videos.json"
ASSETS_PATH = REPO / "operations/catalogue/offer_assets.json"
RELEASE_DIR = REPO / "operations/media/release"
VIDEO_RELEASE_DIR = RELEASE_DIR / "video"
DEFAULT_ROOT = REPO / "operations/media/custody"

ASSETS_SCHEMA = "fluctara.public-offer-assets.v1"

#: How each delivered format is described. The contract requires a codec on an
#: encoded variant and forbids one on a source master, so the roles are not
#: interchangeable labels — they change what a passport may say.
FORMATS: dict[str, dict[str, str]] = {
    "wav_48000_24": {"role": "source_master", "media_type": "audio/wav", "codec": ""},
    "flac_48000_24": {"role": "encoded_variant", "media_type": "audio/flac", "codec": "flac"},
    "mp3_320_cbr": {"role": "encoded_variant", "media_type": "audio/mpeg", "codec": "mp3"},
    "mp4_1080p30": {
        "role": "encoded_variant",
        "media_type": "video/mp4",
        "codec": "h264+aac",
    },
}

CHUNK = 1 << 20


class CustodyError(RuntimeError):
    """An object that cannot be placed, or that is not what it claims to be."""


def digest_of(path: Path) -> str:
    """Return the sha256 of a file, read in blocks rather than held whole."""

    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(CHUNK), b""):
            digest.update(block)
    return digest.hexdigest()


def custody_path(root: Path, sha256: str) -> Path:
    """Return where the delivery service will look for this object."""

    return root / sha256[:2] / sha256


def place(source: Path, target: Path) -> str:
    """Link or copy one object into custody, returning which was done."""

    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        return "present"
    try:
        os.link(source, target)
        return "linked"
    except OSError:
        # Different filesystem, or a filesystem without hard links.
        shutil.copyfile(source, target)
        return "copied"


def passports(
    manifest: dict[str, Any],
    video_manifest: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Return one passport per delivered object, in a fixed order."""

    entries: list[dict[str, Any]] = []
    releases = list(manifest["releases"])
    if video_manifest is not None:
        releases.extend(video_manifest["videos"])
    for release in releases:
        for format_id, record in sorted(release["formats"].items()):
            shape = FORMATS.get(format_id)
            if shape is None:
                raise CustodyError(f"{release['slug']}: unknown format {format_id!r}")
            passport: dict[str, Any] = {
                "asset_id": f"{release['slug']}-{format_id}",
                "programme_id": release["template_id"],
                "version": manifest["release_date"],
                "role": shape["role"],
                "artifact_sha256": record["sha256"],
                "media_type": shape["media_type"],
                "byte_length": record["bytes"],
                "filename": record["file"],
            }
            if shape["codec"]:
                passport["codec"] = shape["codec"]
            entries.append(passport)
    return entries


def stage(root: Path, *, check_only: bool) -> int:
    """Place every rendered object into custody, or verify what is already there."""

    if not MANIFEST_PATH.is_file():
        print("release-custody: FAIL — no release manifest; render first", file=sys.stderr)
        return 1
    if not VIDEO_MANIFEST_PATH.is_file():
        print("release-custody: FAIL — no video manifest; render videos first", file=sys.stderr)
        return 1
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    video_manifest = json.loads(VIDEO_MANIFEST_PATH.read_text(encoding="utf-8"))
    entries = passports(manifest, video_manifest)

    counts = {"linked": 0, "copied": 0, "present": 0}
    bad = 0
    for entry in entries:
        source_root = VIDEO_RELEASE_DIR if entry["media_type"] == "video/mp4" else RELEASE_DIR
        source = source_root / str(entry["filename"])
        target = custody_path(root, str(entry["artifact_sha256"]))

        if check_only:
            if not target.is_file():
                print(f"    MISSING FROM CUSTODY: {entry['asset_id']}", file=sys.stderr)
                bad += 1
            elif target.stat().st_size != entry["byte_length"]:
                print(f"    WRONG LENGTH: {entry['asset_id']}", file=sys.stderr)
                bad += 1
            elif digest_of(target) != entry["artifact_sha256"]:
                print(f"    DIGEST MISMATCH: {entry['asset_id']}", file=sys.stderr)
                bad += 1
            continue

        if not source.is_file():
            print(f"    MISSING RENDER: {entry['filename']}", file=sys.stderr)
            bad += 1
            continue
        # Verified before placing, so a corrupted render cannot enter custody
        # under a digest it no longer has.
        if digest_of(source) != entry["artifact_sha256"]:
            print(f"    RENDER NO LONGER MATCHES MANIFEST: {entry['filename']}", file=sys.stderr)
            bad += 1
            continue
        counts[place(source, target)] += 1

    if bad:
        print(f"release-custody: FAIL — {bad} problems", file=sys.stderr)
        return 1

    if check_only:
        print(f"release-custody: PASS ({len(entries)} objects verified under {root})")
        return 0

    ASSETS_PATH.write_text(
        json.dumps(
            {
                "schema_id": ASSETS_SCHEMA,
                "release_date": manifest["release_date"],
                "assets": entries,
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    total = sum(int(e["byte_length"]) for e in entries)
    print(
        f"release-custody: PASS ({len(entries)} objects, {total / 1e9:.2f} GB — "
        f"{counts['linked']} linked, {counts['copied']} copied, {counts['present']} already there)"
    )
    return 0


def main() -> int:
    """Command line entry point."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(os.environ.get("FLUCTARA_COMMERCE_ASSET_ROOT", "") or DEFAULT_ROOT),
        help="Digest-addressed custody root (default: FLUCTARA_COMMERCE_ASSET_ROOT)",
    )
    parser.add_argument("--check", action="store_true", help="Verify custody rather than write it")
    arguments = parser.parse_args()

    root = arguments.root.expanduser()
    if not root.is_absolute():
        root = (REPO / root).resolve()
    try:
        return stage(root, check_only=arguments.check)
    except CustodyError as error:
        print(f"release-custody: FAIL — {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
