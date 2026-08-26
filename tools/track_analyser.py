# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Local Track Analyser CLI
"""Analyse one local WAVE without upload or input retention."""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from fluctara.audio.track_analysis import (
    TrackAnalysisLimits,
    TrackAnalysisViolation,
    analyse_track,
    canonical_track_analysis_json,
)


def _json_object(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise TrackAnalysisViolation(f"{path} must contain a JSON object")
    return value


def _display(value: object, suffix: str = "") -> str:
    return "unavailable" if value is None else f"{value}{suffix}"


def _text_report(report: dict[str, Any]) -> str:
    source = report["source"]
    metrics = report["metrics"]
    limits = report["limits"]
    comparison = report["programme_comparison"]
    lines = [
        "FLUCTARA local track analysis",
        f"Encoding: {source['encoding']}",
        f"Duration: {_display(source['duration_s'], ' s')}",
        f"Sample rate: {_display(source['sample_rate_hz'], ' Hz')}",
        f"Channels: {source['channels']}",
        f"Integrated loudness: {_display(metrics['integrated_lufs'], ' LUFS')}",
        f"Sample peak: {metrics['sample_peak_linear']} linear full scale",
        f"True peak: {_display(metrics['true_peak_dbtp'], ' dBTP')}",
        f"Silence fraction: {metrics['silence_fraction']}",
        f"Spectral centroid: {_display(metrics['spectral']['centroid_hz'], ' Hz')}",
        f"Declared seams observed: {len(metrics['seams'])}",
        f"Engineering flags: {len(metrics['engineering_flags'])}",
        (
            "Effective limits: "
            f"{limits['max_file_bytes']} bytes, {limits['max_duration_seconds']} seconds, "
            f"{limits['max_seam_frames']} seam frames"
        ),
        "Programme comparison: not requested"
        if comparison is None
        else f"Programme comparison: {comparison['result']}",
        f"Report SHA-256: {report['report_sha256']}",
        "Interpretation limits:",
    ]
    lines.extend(f"- {limitation}" for limitation in report["limitations"])
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    """Run the bounded local track analyser."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("track", type=Path)
    parser.add_argument("--seam-frame", type=int, action="append", default=[])
    parser.add_argument("--reference", type=Path)
    parser.add_argument("--revocations", type=Path)
    parser.add_argument("--max-file-bytes", type=int, default=268_435_456)
    parser.add_argument("--max-duration-seconds", type=int, default=7_200)
    parser.add_argument("--max-seam-frames", type=int, default=128)
    parser.add_argument("--output-format", choices=("text", "json"), default="text")
    args = parser.parse_args(argv)
    try:
        reference = None if args.reference is None else _json_object(args.reference)
        revocations = None if args.revocations is None else _json_object(args.revocations)
        limits = TrackAnalysisLimits(
            max_file_bytes=args.max_file_bytes,
            max_duration_seconds=args.max_duration_seconds,
            max_seam_frames=args.max_seam_frames,
        )
        report = analyse_track(
            args.track,
            seam_frames=args.seam_frame,
            reference=reference,
            revocations=revocations,
            limits=limits,
        )
    except (OSError, json.JSONDecodeError, TrackAnalysisViolation) as exc:
        parser.error(str(exc))
    output = (
        canonical_track_analysis_json(report)
        if args.output_format == "json"
        else _text_report(report)
    )
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
