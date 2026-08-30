#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Render the full-length session every offer sells.
"""Render, tag, measure and record the files a buyer actually receives.

The pricing page says the listed programmes are *"rendered in advance, available
immediately, and reviewed before it is listed"*, and that audio arrives in three
formats at no difference in price. This produces exactly that: for each of the
fifteen offers, the whole session at its full length, as WAV, FLAC and MP3.

**One render, three containers.** The session is rendered once through
``render_protocol_template_wav`` — the same function the application streams
from — and the other two formats are transcoded from that WAV. A second render
path is how the file people pay for quietly stops being the file that was
tested, and lossless transcoding means the three formats are provably the same
audio rather than three things that ought to agree.

**Nothing publishes unmeasured**, the same rule the previews are built under:

- the MP3 is decoded again and the beat recovered from the decoded samples, so a
  codec that moved it is caught rather than shipped;
- the FLAC is decoded and its PCM compared to the WAV's by digest, because
  "lossless" is a claim about a specific encoder invocation, not a law;
- the peak is measured on the render and on the decode, so nothing clips;
- every offer is checked against its template first, so a catalogue that has
  drifted from the engine cannot be pressed into a file.

**Nothing reads the clock.** ``build_sha256`` is a digest of the render inputs
and ``release_date`` is authored, so two runs of this tool produce byte-identical
files. Delivery is digest-addressed; a build time would give the same render a
different identity every run.

The output is staged locally and is not in the repository — see
``operations/media`` in ``.gitignore`` and ``operations/deploy_media.sh``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import numpy as np
import numpy.typing as npt

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO))

from fluctara.audio.tagging import (  # noqa: E402
    SessionTags,
    ffmpeg_metadata_arguments,
    riff_info_chunk,
)
from fluctara.canonical import canonical_digest  # noqa: E402
from fluctara.protocols.templates import (  # noqa: E402
    PROTOCOL_TEMPLATES,
    render_protocol_template_wav,
)
from tools.build_offer_previews import measure_beat  # noqa: E402

#: Authored with the release, never taken from the clock.
RELEASE_DATE = "2026-08-30"

#: Schema of the manifest this tool writes.
RELEASE_SCHEMA = "fluctara.public-offer-releases.v1"

OFFERS_PATH = REPO / "operations/catalogue/build_offers.json"
MANIFEST_PATH = REPO / "operations/catalogue/offer_releases.json"
RELEASE_DIR = REPO / "operations/media/release"

#: The contract's three delivered audio formats, in
#: :class:`fluctara.contracts.build_to_order.AudioFormat`. One sample rate and
#: one bit depth across all three: the lossy format is a container choice, not a
#: quality tier, and a buyer paying one price for three files should get three
#: renderings of one master rather than three different masters.
SAMPLE_RATE = 48_000
BIT_DEPTH: Literal[24] = 24

SOFTWARE = "fluctara/build_offer_releases"

#: How far the beat recovered from the decoded MP3 may sit from the declared one.
BEAT_TOLERANCE_HZ = 0.01

#: Decoded peak above which the file would clip on a listener's hardware.
PEAK_CEILING = 0.99

#: Seconds of the main phase decoded back for the beat measurement. The whole
#: file would be gigabytes in memory for no more certainty: the beat is a
#: property of the phase, so a window inside it measures the same quantity.
MEASURE_SECONDS = 60.0


class ReleaseError(RuntimeError):
    """A file that would misdescribe the session it claims to be."""


@dataclass(frozen=True)
class Session:
    """One offer, resolved against the template that actually renders it."""

    slug: str
    name: str
    band: str
    template_id: str
    minutes: int
    beat_hz: float
    carrier_hz: float
    main_phase_name: str
    main_phase_starts_at_minute: float


def load_offers() -> list[dict[str, Any]]:
    """Return the published offers."""

    return list(json.loads(OFFERS_PATH.read_text(encoding="utf-8"))["offers"])


def resolve(offer: dict[str, Any]) -> Session:
    """Bind an offer to its template, refusing any disagreement between them.

    The offer's headline beat and carrier are its **main phase**, not a constant
    the session holds, so they are checked against that phase rather than against
    the first one.
    """

    matches = [t for t in PROTOCOL_TEMPLATES.values() if t.name == offer["name"]]
    if len(matches) != 1:
        raise ReleaseError(f"{offer['slug']}: expected one template named {offer['name']!r}")
    template = matches[0]

    if len(template.phases) != int(offer["phases"]):
        raise ReleaseError(
            f"{offer['slug']}: offer declares {offer['phases']} phases, "
            f"template has {len(template.phases)}"
        )
    if abs(template.total_duration_minutes - float(offer["minutes"])) > 1e-9:
        raise ReleaseError(
            f"{offer['slug']}: offer declares {offer['minutes']} minutes, "
            f"template totals {template.total_duration_minutes}"
        )

    elapsed = 0.0
    main = None
    for phase in template.phases:
        if phase.phase_type == "main" and main is None:
            main = (phase, elapsed)
        elapsed += phase.duration_minutes
    if main is None:
        raise ReleaseError(f"{offer['slug']}: template has no main phase")
    phase, offset = main

    if abs(phase.beat_hz - float(offer["beat_hz"])) > 1e-9:
        raise ReleaseError(
            f"{offer['slug']}: offer advertises a {offer['beat_hz']} Hz beat, "
            f"the main phase runs at {phase.beat_hz}"
        )
    if abs(phase.carrier_hz - float(offer["carrier_hz"])) > 1e-9:
        raise ReleaseError(
            f"{offer['slug']}: offer advertises a {offer['carrier_hz']} Hz carrier, "
            f"the main phase runs at {phase.carrier_hz}"
        )

    return Session(
        slug=str(offer["slug"]),
        name=str(offer["name"]),
        band=str(offer["band"]),
        template_id=template.id,
        minutes=int(offer["minutes"]),
        beat_hz=float(phase.beat_hz),
        carrier_hz=float(phase.carrier_hz),
        main_phase_name=str(phase.name),
        main_phase_starts_at_minute=offset,
    )


def identity_of(session: Session) -> str:
    """Return the digest that names this render, computed from its inputs.

    Not from the audio: the tag block carries this digest, so hashing the output
    would be circular. Everything that changes a sample is in here.
    """

    template = PROTOCOL_TEMPLATES[session.template_id]
    return canonical_digest(
        {
            "template_id": session.template_id,
            "sample_rate": SAMPLE_RATE,
            "bit_depth": BIT_DEPTH,
            "phases": [
                {
                    "name": phase.name,
                    "role": phase.phase_type,
                    "minutes": phase.duration_minutes,
                    "beat_hz": phase.beat_hz,
                    "carrier_hz": phase.carrier_hz,
                    "volume": phase.volume,
                    "modulation_depth": phase.modulation_depth,
                }
                for phase in template.phases
            ],
        }
    )


def tags_for(session: Session) -> SessionTags:
    """Return the description the delivered file carries inside it."""

    return SessionTags(
        title=session.name,
        programme_id=session.template_id,
        programme_version=RELEASE_DATE,
        band=session.band,
        beat_hz=session.beat_hz,
        carrier_hz=session.carrier_hz,
        duration_minutes=session.minutes,
        build_sha256=identity_of(session),
        release_date=RELEASE_DATE,
        # No CopyMark. A marked copy traces a leak and ends digest-addressed
        # deduplication to do it; see fluctara.licensing.personal_use.CopyMark.
    )


def transcode(source: Path, destination: Path, tags: SessionTags, codec: tuple[str, ...]) -> None:
    """Write one container from the rendered master, carrying the same tags."""

    command = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(source),
        *codec,
        *ffmpeg_metadata_arguments(tags),
        # Without this ffmpeg stamps the encoder's own version string, which
        # makes the file different on a machine with a different ffmpeg and
        # breaks the digest the delivery is addressed by.
        "-bitexact",
        str(destination),
    ]
    result = subprocess.run(command, capture_output=True, check=False)
    if result.returncode != 0:
        raise ReleaseError(f"ffmpeg refused {destination.name}: {result.stderr.decode()[:400]}")


def pcm_digest(path: Path) -> str:
    """Return the digest of a file's decoded samples, streamed rather than held.

    Comparing containers by digest would only say they are different files. This
    compares what comes *out* of them, which is the claim being checked.
    """

    command = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(path),
        "-f",
        "s24le",
        "-acodec",
        "pcm_s24le",
        "pipe:1",
    ]
    digest = hashlib.sha256()
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
        stream = process.stdout
        if stream is None:  # pragma: no cover - Popen was asked for a pipe
            raise ReleaseError(f"ffmpeg gave no output for {path.name}")
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
        if process.wait() != 0:
            raise ReleaseError(f"ffmpeg could not decode {path.name}")
    return digest.hexdigest()


def decode_window(path: Path, start_s: float, seconds: float) -> npt.NDArray[np.float64]:
    """Decode a window of a file to frame-major float samples."""

    command = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-ss",
        f"{start_s:.6f}",
        "-t",
        f"{seconds:.6f}",
        "-i",
        str(path),
        "-f",
        "f32le",
        "-acodec",
        "pcm_f32le",
        "pipe:1",
    ]
    result = subprocess.run(command, capture_output=True, check=False)
    if result.returncode != 0:
        raise ReleaseError(f"ffmpeg could not decode a window of {path.name}")
    return np.frombuffer(result.stdout, dtype=np.float32).astype(np.float64).reshape(-1, 2)


def file_entry(path: Path) -> dict[str, Any]:
    """Return the manifest record for one delivered file."""

    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return {"file": path.name, "bytes": path.stat().st_size, "sha256": digest.hexdigest()}


def build(session: Session, *, destination_dir: Path) -> dict[str, Any]:
    """Render one session into all three formats, measuring before recording."""

    tags = tags_for(session)
    stem = f"{session.slug}-{session.minutes}min"
    wav_path = destination_dir / f"{stem}.wav"
    flac_path = destination_dir / f"{stem}.flac"
    mp3_path = destination_dir / f"{stem}.mp3"

    wav = render_protocol_template_wav(
        session.template_id,
        sample_rate=SAMPLE_RATE,
        bit_depth=BIT_DEPTH,
        info_chunk=riff_info_chunk(tags, software=SOFTWARE),
    )
    wav_path.write_bytes(wav)
    del wav

    transcode(wav_path, flac_path, tags, ("-c:a", "flac", "-sample_fmt", "s32"))
    transcode(wav_path, mp3_path, tags, ("-c:a", "libmp3lame", "-b:a", "320k", "-ar", "48000"))

    # Lossless is a claim about this encoder invocation, so check it.
    if pcm_digest(flac_path) != pcm_digest(wav_path):
        raise ReleaseError(f"{session.slug}: the FLAC does not decode to the rendered samples")

    # The beat is measured where the offer advertises it, out of the lossy file.
    start = session.main_phase_starts_at_minute * 60.0
    decoded = decode_window(mp3_path, start, MEASURE_SECONDS)
    if len(decoded) < SAMPLE_RATE * 5:
        raise ReleaseError(f"{session.slug}: decoded window too short to measure")
    measured = measure_beat(decoded[:, 0], decoded[:, 1])
    peak = float(np.max(np.abs(decoded)))

    if abs(measured - session.beat_hz) > BEAT_TOLERANCE_HZ:
        raise ReleaseError(
            f"{session.slug}: beat did not survive the codec — "
            f"declared {session.beat_hz} Hz, recovered {measured:.4f} Hz"
        )
    if peak > PEAK_CEILING:
        raise ReleaseError(f"{session.slug}: decoded peak {peak:.4f} would clip")

    return {
        "slug": session.slug,
        "template_id": session.template_id,
        "minutes": session.minutes,
        "band": session.band,
        "beat_hz": session.beat_hz,
        "carrier_hz": session.carrier_hz,
        "main_phase_name": session.main_phase_name,
        "main_phase_starts_at_minute": session.main_phase_starts_at_minute,
        "measured_beat_hz": round(measured, 4),
        "decoded_peak": round(peak, 4),
        "build_sha256": tags.build_sha256,
        "sample_rate": SAMPLE_RATE,
        "bit_depth": BIT_DEPTH,
        "formats": {
            "wav_48000_24": file_entry(wav_path),
            "flac_48000_24": file_entry(flac_path),
            "mp3_320_cbr": file_entry(mp3_path),
        },
    }


def main() -> int:
    """Command line entry point."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", help="Build a single offer by slug")
    parser.add_argument(
        "--check", action="store_true", help="Verify the staged files against the manifest"
    )
    arguments = parser.parse_args()

    offers = load_offers()
    if arguments.only:
        offers = [o for o in offers if o["slug"] == arguments.only]
        if not offers:
            print(f"offer-releases: FAIL — no offer named {arguments.only!r}", file=sys.stderr)
            return 1

    if arguments.check:
        return verify(offers)

    RELEASE_DIR.mkdir(parents=True, exist_ok=True)
    entries: list[dict[str, Any]] = []
    total = 0
    try:
        for offer in offers:
            session = resolve(offer)
            entry = build(session, destination_dir=RELEASE_DIR)
            entries.append(entry)
            size = sum(int(f["bytes"]) for f in entry["formats"].values())
            total += size
            print(
                f"  {session.slug:34} {session.minutes:3d} min  "
                f"{session.beat_hz:5.1f} Hz -> measured {entry['measured_beat_hz']:.4f}  "
                f"{size / 1e6:7.1f} MB"
            )
    except ReleaseError as error:
        print(f"offer-releases: FAIL — {error}", file=sys.stderr)
        return 1

    if not arguments.only:
        MANIFEST_PATH.write_text(
            json.dumps(
                {
                    "schema_id": RELEASE_SCHEMA,
                    "release_date": RELEASE_DATE,
                    "sample_rate": SAMPLE_RATE,
                    "bit_depth": BIT_DEPTH,
                    "releases": entries,
                },
                indent=2,
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )
    print(
        f"offer-releases: PASS ({len(entries)} sessions, "
        f"{sum(e['minutes'] for e in entries)} minutes, {total / 1e9:.2f} GB)"
    )
    return 0


def verify(offers: list[dict[str, Any]]) -> int:
    """Check the staged files against the committed manifest."""

    if not MANIFEST_PATH.is_file():
        print("offer-releases: FAIL — no manifest; run without --check first", file=sys.stderr)
        return 1
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    by_slug = {entry["slug"]: entry for entry in manifest["releases"]}
    wanted = {str(offer["slug"]) for offer in offers}
    bad = 0
    for slug in sorted(wanted):
        entry = by_slug.get(slug)
        if entry is None:
            print(f"    MISSING FROM MANIFEST: {slug}", file=sys.stderr)
            bad += 1
            continue
        for name, record in sorted(entry["formats"].items()):
            path = RELEASE_DIR / str(record["file"])
            if not path.is_file():
                print(f"    MISSING: {record['file']}", file=sys.stderr)
                bad += 1
            elif file_entry(path)["sha256"] != record["sha256"]:
                print(f"    DIGEST MISMATCH ({name}): {record['file']}", file=sys.stderr)
                bad += 1
    if bad:
        print(f"offer-releases: FAIL — {bad} problems", file=sys.stderr)
        return 1
    print(f"offer-releases: PASS ({len(wanted)} sessions verified against the manifest)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
