# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Ambient source character measurement command
"""Report how much each ambient source develops over a session, as evidence."""

from __future__ import annotations

import argparse
import dataclasses
import json
from pathlib import Path

from fluctara.audio.ambient_character import characterise
from fluctara.audio.ambient_stream import AmbientSpan, AmbientStreamError

#: Sources measured when none is named, in catalogue order.
KINDS = ("rain", "forest", "stream", "ocean", "wind", "fire", "night")


def main() -> int:
    """Measure one or every source and write a JSON record; return 0 on success."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", help="one source id; every active source when omitted")
    parser.add_argument("--source-version", default="1.0.0")
    parser.add_argument("--sample-rate-hz", type=int, default=48_000)
    parser.add_argument("--start-frame", type=int, default=0)
    parser.add_argument("--minutes", type=float, default=25.0)
    parser.add_argument("--window-seconds", type=float, default=30.0)
    parser.add_argument("--hop-seconds", type=float, default=0.25)
    parser.add_argument("--output", type=Path, help="write the record here; never overwritten")
    args = parser.parse_args()
    if args.output is not None and args.output.exists():
        parser.error("output already exists; evidence must not be overwritten")
    sources = [args.source] if args.source else [f"procedural-gentle-{kind}" for kind in KINDS]
    frame_count = int(args.minutes * 60 * args.sample_rate_hz)
    measured = []
    for source_id in sources:
        span = AmbientSpan(
            source_id=source_id,
            source_version=args.source_version,
            sample_rate_hz=args.sample_rate_hz,
            start_frame=args.start_frame,
            frame_count=frame_count,
        )
        try:
            character = characterise(span, args.window_seconds, args.hop_seconds)
        except (AmbientStreamError, ValueError) as error:
            parser.error(f"{source_id}: {error}")
        measured.append({**dataclasses.asdict(span), **dataclasses.asdict(character)})
        print(
            f"{source_id:30s} rms {character.rms_mean:8.5f} "
            f"var {character.rms_variation:7.4f}  "
            f"centroid {character.centroid_mean_hz:8.1f} var {character.centroid_variation:7.4f}  "
            f"slope {character.modulation_slope:7.3f}"
        )
    record = {
        "schema_version": "fluctara.ambient-source-character.v1",
        "window_seconds": args.window_seconds,
        "hop_seconds": args.hop_seconds,
        "sources": measured,
    }
    if args.output is not None:
        with args.output.open("x", encoding="utf-8") as destination:
            destination.write(json.dumps(record, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
