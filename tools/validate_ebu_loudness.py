#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
"""Validate the private EBU Loudness Test Set v5.0 against FLUCTARA.

The corpus itself is © EBU and is never copied into this repository. Expected
responses and tolerances are from EBU Tech 3341 v4 (2023), Table 1, and EBU
Tech 3342 v4 (2023), Table 1. This tool covers the file-based meter subset;
live-meter sequences 11 and 14 are declared not applicable rather than passed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from fluctara.audio.conformance import (
    integrated_loudness,
    loudness_range,
    maximum_momentary_loudness,
    maximum_short_term_loudness,
    true_peak_linear,
)
from fluctara.audio.quality import decode_wav

EXPECTED_ARCHIVE_SHA256 = "9cc500b4df83f7c21855c74dce795ef5209a752bf884253ae57d0ce512efb062"


@dataclass(frozen=True)
class VectorResult:
    """One official expected response compared with an observed measure."""

    vector: str
    filename: str
    metric: str
    expected: float
    observed: float | None
    lower_tolerance: float
    upper_tolerance: float
    passed: bool


def _sha256(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def _measure(path: Path, metric: str) -> float | None:
    samples, wave = decode_wav(path.read_bytes())
    sample_rate_hz = wave["sample_rate"]
    measurements: dict[str, Callable[[], float | None]] = {
        "integrated_lufs": lambda: integrated_loudness(samples, sample_rate_hz),
        "maximum_momentary_lufs": lambda: maximum_momentary_loudness(samples, sample_rate_hz),
        "maximum_short_term_lufs": lambda: maximum_short_term_loudness(samples, sample_rate_hz),
        "loudness_range_lu": lambda: loudness_range(samples, sample_rate_hz),
        "maximum_true_peak_dbtp": lambda: (
            20.0 * math.log10(peak)
            if (peak := true_peak_linear(samples, sample_rate_hz)) > 0.0
            else None
        ),
    }
    return measurements[metric]()


def _result(
    corpus: Path,
    vector: str,
    filename: str,
    metric: str,
    expected: float,
    lower_tolerance: float,
    upper_tolerance: float | None = None,
) -> VectorResult:
    observed = _measure(corpus / filename, metric)
    upper = lower_tolerance if upper_tolerance is None else upper_tolerance
    passed = observed is not None and expected - lower_tolerance <= observed <= expected + upper
    return VectorResult(
        vector=vector,
        filename=filename,
        metric=metric,
        expected=expected,
        observed=observed,
        lower_tolerance=lower_tolerance,
        upper_tolerance=upper,
        passed=passed,
    )


def _numbered_files(corpus: Path, prefix: str) -> list[Path]:
    def number(path: Path) -> int:
        return int(path.name.removeprefix(prefix).split("-", 1)[0])

    return sorted(corpus.glob(f"{prefix}*"), key=number)


def validate(corpus: Path, archive: Path | None = None) -> dict[str, Any]:
    """Return a complete fail-closed receipt for the applicable official vectors."""
    if not corpus.is_dir() or not (corpus / "readme.txt").is_file():
        raise ValueError("corpus must be the extracted EBU Loudness Test Set v5.0 directory")
    archive_sha256 = _sha256(archive) if archive is not None else None
    if archive_sha256 is not None and archive_sha256 != EXPECTED_ARCHIVE_SHA256:
        raise ValueError("archive SHA-256 does not match the reviewed EBU v5.0 object")

    results = [
        _result(corpus, f"Tech 3341 #{number}", filename, "integrated_lufs", expected, 0.1)
        for number, filename, expected in (
            (1, "seq-3341-1-16bit.wav", -23.0),
            (2, "seq-3341-2-16bit.wav", -33.0),
            (3, "seq-3341-3-16bit-v02.wav", -23.0),
            (4, "seq-3341-4-16bit-v02.wav", -23.0),
            (5, "seq-3341-5-16bit-v02.wav", -23.0),
            (6, "seq-3341-6-5channels-16bit.wav", -23.0),
            (7, "seq-3341-7_seq-3342-5-24bit.wav", -23.0),
            (8, "seq-3341-2011-8_seq-3342-6-24bit-v02.wav", -23.0),
        )
    ]
    results.append(
        _result(
            corpus, "Tech 3341 #9", "seq-3341-9-24bit.wav", "maximum_short_term_lufs", -23.0, 0.1
        )
    )
    results.extend(
        _result(
            corpus,
            f"Tech 3341 #10.{index}",
            path.name,
            "maximum_short_term_lufs",
            -23.0,
            0.1,
        )
        for index, path in enumerate(_numbered_files(corpus, "seq-3341-10-"), start=1)
    )
    results.append(
        _result(
            corpus, "Tech 3341 #12", "seq-3341-12-24bit.wav", "maximum_momentary_lufs", -23.0, 0.1
        )
    )
    results.extend(
        _result(
            corpus,
            f"Tech 3341 #13.{index}",
            path.name,
            "maximum_momentary_lufs",
            -23.0,
            0.1,
        )
        for index, path in enumerate(_numbered_files(corpus, "seq-3341-13-"), start=1)
    )
    results.extend(
        _result(
            corpus,
            f"Tech 3341 #{number}",
            f"seq-3341-{number}-24bit.wav.wav",
            "maximum_true_peak_dbtp",
            expected,
            0.4,
            0.2,
        )
        for number, expected in (
            (15, -6.0),
            (16, -6.0),
            (17, -6.0),
            (18, -6.0),
            (19, 3.0),
            (20, 0.0),
            (21, 0.0),
            (22, 0.0),
            (23, 0.0),
        )
    )
    results.extend(
        _result(corpus, f"Tech 3342 #{number}", filename, "loudness_range_lu", expected, 1.0)
        for number, filename, expected in (
            (1, "seq-3342-1-16bit.wav", 10.0),
            (2, "seq-3342-2-16bit.wav", 5.0),
            (3, "seq-3342-3-16bit.wav", 20.0),
            (4, "seq-3342-4-16bit.wav", 15.0),
            (5, "seq-3341-7_seq-3342-5-24bit.wav", 5.0),
            (6, "seq-3341-2011-8_seq-3342-6-24bit-v02.wav", 15.0),
        )
    )
    passed = all(result.passed for result in results)
    return {
        "schema_version": "fluctara.ebu-loudness-v5-validation.v1",
        "authority": (
            "private internal R&D minimum-requirement evidence; © EBU; not certification, "
            "logo permission, commercial-use permission, hearing safety, or full accuracy proof"
        ),
        "corpus_version": "EBU Loudness Test Set v5.0, 2016-03-30",
        "archive_sha256": archive_sha256,
        "expected_archive_sha256": EXPECTED_ARCHIVE_SHA256,
        "applicable_vectors": len(results),
        "passed_vectors": sum(result.passed for result in results),
        "not_applicable": [
            "Tech 3341 #11 live-meter successive short-term readings",
            "Tech 3341 #14 live-meter successive momentary readings",
            "WAVE_FORMAT_EXTENSIBLE duplicate of the measured Tech 3341 #6 5.0 signal",
        ],
        "passed": passed,
        "results": [asdict(result) for result in results],
    }


def main() -> int:
    """Validate arguments, write optional JSON evidence, and fail on any vector."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("corpus", type=Path)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--output", type=Path)
    arguments = parser.parse_args()
    receipt = validate(arguments.corpus, arguments.archive)
    rendered = json.dumps(receipt, indent=2, sort_keys=True) + "\n"
    if arguments.output is not None:
        arguments.output.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return 0 if receipt["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
