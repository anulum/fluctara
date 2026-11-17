#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Build the per-offer preview excerpts
"""Render one thirty-second preview per build offer, and measure it before it ships.

**The excerpt comes from the main phase, not from the start of the programme.**
Every template opens with an induction phase whose beat and carrier are not the
ones the offer advertises — ``deep_sleep_induction`` opens in alpha at 10 Hz and
only reaches its advertised 2.5 Hz delta twenty minutes in. A preview cut from
the opening would therefore advertise the wrong signal. The main phase is the
one the offer names, and it is the one a listener is buying.

**A preview is a render of the main phase, not a slice of a delivered file.**
The delivered file does not exist yet — sessions are built to order. Because a
main phase holds constant parameters for its whole length, rendering thirty
seconds at those parameters gives the same signal a listener would meet on
entering that phase, up to where in the cycle it starts. The manifest states
this rather than implying the excerpt was cut from a master.

**Nothing publishes unmeasured.** Binaural construction lives in the
relationship between the two channels, and a lossy codec is entitled to damage
it. So every encoded preview is decoded again and the inter-channel beat is
recovered from it. A preview whose beat has moved is refused, not shipped with a
caveat.

**Bytes must not move between runs.** Nothing here reads the clock: the release
date is authored, the build digest is computed from the render parameters, and
re-running the tool on unchanged inputs produces identical files. A preview that
changed every build would break the digest-addressed custody the rest of the
system depends on.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from fluctara.audio.quality import observe_codec_survival  # noqa: E402
from fluctara.audio.synthesizer import (  # noqa: E402
    AudioSynthesizer,
    BinauralParams,
    stereo_to_wav_bytes,
)
from fluctara.audio.tagging import SessionTags, ffmpeg_metadata_arguments  # noqa: E402
from fluctara.canonical import canonical_digest  # noqa: E402
from fluctara.protocols.templates import PROTOCOL_TEMPLATES  # noqa: E402

#: Authored with this tool, never taken from the clock. Delivered and preview
#: files alike are addressed by digest, so a build time would give the same
#: render a different identity on every run.
PREVIEW_RELEASE_DATE = "2026-08-30"

#: Schema of the manifest this tool writes.
PREVIEW_SCHEMA = "fluctara.public-offer-previews.v1"

OFFERS_PATH = REPO / "operations/catalogue/build_offers.json"
MANIFEST_PATH = REPO / "operations/catalogue/offer_previews.json"

#: Where a built preview is staged, and why it is not under ``docs/site``.
#:
#: Audio does not belong in this repository. Fifteen thirty-second excerpts are
#: 17.2 MB of binary that git stores for ever and that the published site would
#: carry into every clone; the repository is private by default, so serving them
#: from Pages means opening it, and large-file storage is billed. They are also
#: not source: this tool renders them deterministically from the templates, so
#: the manifest's digest is the thing worth keeping under version control and the
#: bytes are a build output.
#:
#: They are staged here, ignored by git, and published to the media host.
ASSET_DIR = REPO / "operations/media/preview"

#: Origin the published site loads previews from.
#:
#: The site is static and served from GitHub Pages; the media is served from the
#: application host (netcup since 2026-11-16) that already terminates TLS for it. That makes every
#: preview a cross-origin load, which needs three things together or it fails
#: quietly: ``media-src`` on the page's CSP, ``Access-Control-Allow-Origin`` on
#: the media host, and ``crossorigin`` on the audio element — the last because
#: the player attaches Web Audio analysers to draw from the signal, and a
#: cross-origin element without CORS taints the node so the analysers read
#: silence while the audio plays normally.
MEDIA_ORIGIN = "https://app.fluctara.com"
MEDIA_PATH = "media/preview"

SECONDS = 30.0
SAMPLE_RATE = 48_000
BIT_DEPTH = 24
MP3_BITRATE = "320k"

#: A hard cut at either end of an excerpt clicks. A quarter of a second is long
#: enough to remove the transient and short enough not to hide the signal.
FADE_SECONDS = 0.25

#: The beat is the product. If a codec moves it by more than this, the preview
#: misrepresents what it previews and is refused.
BEAT_TOLERANCE_HZ = 0.01

#: Refuse anything that would clip on a listener's hardware.
PEAK_CEILING = 0.99


class PreviewError(RuntimeError):
    """A preview that would misrepresent the offer it previews."""


@dataclass(frozen=True)
class Excerpt:
    """One offer's preview, and everything a reader needs to check it."""

    slug: str
    template_id: str
    phase_name: str
    offset_minutes: float
    beat_hz: float
    carrier_hz: float
    amplitude: float


def load_offers() -> list[dict[str, Any]]:
    """Return the published build offers."""

    return list(json.loads(OFFERS_PATH.read_text(encoding="utf-8"))["offers"])


def main_phase_excerpt(offer: dict[str, Any]) -> Excerpt:
    """Locate the main phase of the template this offer advertises.

    Raises
    ------
    PreviewError
        If no template matches, if it declares no main phase, or if the main
        phase disagrees with the beat and carrier the offer advertises. The last
        case is the one worth catching: it means the catalogue and the engine
        have drifted apart.
    """

    matches = [t for t in PROTOCOL_TEMPLATES.values() if t.name == offer["name"]]
    if len(matches) != 1:
        raise PreviewError(f"{offer['slug']}: expected one template named {offer['name']!r}")
    template = matches[0]

    mains = [phase for phase in template.phases if phase.phase_type == "main"]
    if not mains:
        raise PreviewError(f"{offer['slug']}: template {template.id} declares no main phase")
    main = mains[0]

    index = template.phases.index(main)
    offset = sum(phase.duration_minutes for phase in template.phases[:index])

    if abs(main.beat_hz - float(offer["beat_hz"])) > 1e-9:
        raise PreviewError(
            f"{offer['slug']}: offer advertises {offer['beat_hz']} Hz beat, "
            f"template main phase is {main.beat_hz} Hz"
        )
    if abs(main.carrier_hz - float(offer["carrier_hz"])) > 1e-9:
        raise PreviewError(
            f"{offer['slug']}: offer advertises {offer['carrier_hz']} Hz carrier, "
            f"template main phase is {main.carrier_hz} Hz"
        )

    return Excerpt(
        slug=str(offer["slug"]),
        template_id=template.id,
        phase_name=main.name,
        offset_minutes=float(offset),
        beat_hz=float(main.beat_hz),
        carrier_hz=float(main.carrier_hz),
        amplitude=float(main.volume),
    )


def render(excerpt: Excerpt) -> tuple[npt.NDArray[np.float32], npt.NDArray[np.float32]]:
    """Render the excerpt and taper both ends so it does not click."""

    synth = AudioSynthesizer(sample_rate=SAMPLE_RATE)
    params = BinauralParams(
        carrier_hz=excerpt.carrier_hz,
        beat_hz=excerpt.beat_hz,
        amplitude=excerpt.amplitude,
    )
    left, right = synth.binaural(params, SECONDS)

    taper = int(FADE_SECONDS * SAMPLE_RATE)
    ramp = np.linspace(0.0, 1.0, taper, dtype=np.float32)
    envelope = np.ones(left.size, dtype=np.float32)
    envelope[:taper] = ramp
    envelope[-taper:] = ramp[::-1]
    return left * envelope, right * envelope


def measure_beat(
    left: npt.NDArray[np.floating[Any]], right: npt.NDArray[np.floating[Any]]
) -> float:
    """Recover the inter-channel beat from the samples themselves.

    Measured rather than assumed, and measured on the decoded audio rather than
    on what was encoded — the whole point is to catch a codec that moved it.
    The instantaneous phase difference of two steady tones advances linearly at
    the beat rate, so a straight-line fit to the unwrapped difference recovers
    the beat far more precisely than an FFT bin at this length.
    """

    from scipy.signal import hilbert

    edge = int(1.0 * SAMPLE_RATE)
    a = np.asarray(hilbert(np.asarray(left, dtype=np.float64)))[edge:-edge]
    b = np.asarray(hilbert(np.asarray(right, dtype=np.float64)))[edge:-edge]
    difference = np.unwrap(np.angle(b) - np.angle(a))
    seconds = np.arange(difference.size, dtype=np.float64) / SAMPLE_RATE
    slope = float(np.polyfit(seconds, difference, 1)[0])
    return abs(slope) / (2.0 * np.pi)


def encode_mp3(wav: bytes, tags: SessionTags, destination: Path) -> bytes:
    """Encode to constant-bitrate MP3 with the session's own tags written in."""

    command = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        "pipe:0",
        "-codec:a",
        "libmp3lame",
        "-b:a",
        MP3_BITRATE,
        "-write_xing",
        "0",
        *ffmpeg_metadata_arguments(tags),
        "-f",
        "mp3",
        str(destination),
    ]
    result = subprocess.run(command, input=wav, capture_output=True, check=False)
    if result.returncode != 0:
        raise PreviewError(f"ffmpeg refused {destination.name}: {result.stderr.decode()[:400]}")
    return destination.read_bytes()


def decode_mp3(path: Path) -> npt.NDArray[np.float64]:
    """Decode an encoded preview back to frame-major float samples."""

    command = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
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
        raise PreviewError(f"ffmpeg could not decode {path.name}")
    flat = np.frombuffer(result.stdout, dtype=np.float32).astype(np.float64)
    return flat.reshape(-1, 2)


def build(excerpt: Excerpt, offer: dict[str, Any], *, destination_dir: Path) -> dict[str, Any]:
    """Render, encode, measure, and refuse anything that misrepresents the offer.

    ``destination_dir`` is where the encoded file lands. A dry run passes a
    temporary directory rather than the published one: an earlier version wrote
    to the real path and deleted it afterwards, which destroyed every existing
    preview the first time it ran.
    """

    left, right = render(excerpt)
    identity = canonical_digest(
        {
            "beat_hz": excerpt.beat_hz,
            "carrier_hz": excerpt.carrier_hz,
            "amplitude": excerpt.amplitude,
            "seconds": SECONDS,
            "sample_rate": SAMPLE_RATE,
            "bit_depth": BIT_DEPTH,
            "fade_seconds": FADE_SECONDS,
            "template_id": excerpt.template_id,
            "phase": excerpt.phase_name,
        }
    )
    tags = SessionTags(
        title=f"{offer['name']} — {excerpt.phase_name} excerpt",
        programme_id=excerpt.template_id,
        programme_version=PREVIEW_RELEASE_DATE,
        band=str(offer["band"]),
        beat_hz=excerpt.beat_hz,
        carrier_hz=excerpt.carrier_hz,
        duration_minutes=1,
        build_sha256=identity,
        release_date=PREVIEW_RELEASE_DATE,
    )

    wav = stereo_to_wav_bytes(left, right, SAMPLE_RATE, BIT_DEPTH)
    destination = destination_dir / f"{excerpt.slug}-main-30s.mp3"
    encoded = encode_mp3(wav, tags, destination)

    decoded = decode_mp3(destination)
    measured = measure_beat(decoded[:, 0], decoded[:, 1])
    peak = float(np.max(np.abs(decoded)))
    survival = observe_codec_survival(
        np.stack([left, right], axis=1).astype(np.float64)[: len(decoded)],
        decoded[: len(left)],
    )

    if abs(measured - excerpt.beat_hz) > BEAT_TOLERANCE_HZ:
        destination.unlink(missing_ok=True)
        raise PreviewError(
            f"{excerpt.slug}: beat did not survive the codec — "
            f"declared {excerpt.beat_hz} Hz, recovered {measured:.4f} Hz"
        )
    if peak > PEAK_CEILING:
        destination.unlink(missing_ok=True)
        raise PreviewError(f"{excerpt.slug}: decoded peak {peak:.4f} would clip")
    return {
        "slug": excerpt.slug,
        "file": f"{MEDIA_ORIGIN}/{MEDIA_PATH}/{destination.name}",
        "template_id": excerpt.template_id,
        "phase_name": excerpt.phase_name,
        "phase_starts_at_minute": excerpt.offset_minutes,
        "beat_hz": excerpt.beat_hz,
        "carrier_hz": excerpt.carrier_hz,
        "seconds": SECONDS,
        "bytes": len(encoded),
        "sha256": hashlib.sha256(encoded).hexdigest(),
        "build_sha256": identity,
        "measured_beat_hz": round(measured, 6),
        "decoded_peak": round(peak, 6),
        "channel_correlation": survival.get("per_channel_correlation"),
    }


def run(*, write: bool) -> int:
    """Build every preview, or report the first that misrepresents its offer."""

    entries: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="fluctara-preview-") as scratch:
        target = ASSET_DIR if write else Path(scratch)
        target.mkdir(parents=True, exist_ok=True)
        for offer in load_offers():
            excerpt = main_phase_excerpt(offer)
            entry = build(excerpt, offer, destination_dir=target)
            entries.append(entry)
            print(
                f"  {entry['slug']:<32} {entry['phase_name']:<18} "
                f"from {entry['phase_starts_at_minute']:>4.0f} min  "
                f"{entry['beat_hz']:>5} Hz beat -> measured {entry['measured_beat_hz']:.4f}  "
                f"{entry['bytes'] / 1_048_576:.2f} MB"
            )

    total = sum(int(entry["bytes"]) for entry in entries)
    if write:
        MANIFEST_PATH.write_text(
            json.dumps(
                {
                    "schema_id": PREVIEW_SCHEMA,
                    "release_date": PREVIEW_RELEASE_DATE,
                    "seconds": SECONDS,
                    "encoding": f"MP3 {MP3_BITRATE} constant bitrate",
                    "source": "rendered at the main phase parameters, not cut from a master",
                    "previews": entries,
                },
                indent=2,
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )
    print(f"\npublic-offer-previews: PASS ({len(entries)} previews, {total / 1_048_576:.1f} MB)")
    return 0


def main() -> int:
    """Command line entry point."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Measure every preview but leave no files behind",
    )
    arguments = parser.parse_args()
    try:
        return run(write=not arguments.dry_run)
    except PreviewError as error:
        print(f"public-offer-previews: FAIL — {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
