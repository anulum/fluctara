# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Native render and encrypted custody memory profile
"""Measure isolated Linux process peaks for the actual resource execution path.

Run with the backend virtualenv and --output pointing to a new private JSON file.
Each bounded case gets a fresh process and temporary SQLite store. Measurements
include native stereo synthesis, WAV encoding, encrypted publication, verification
and simultaneous retained responses. They exclude HTTP/server baseline, ZIP/model
pipelines and production load; they are not a safe concurrency-limit calculator.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import platform
import resource
import secrets
import subprocess
import sys
import tempfile
import time
import tracemalloc
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from typing import TypedDict


class Measurement(TypedDict):
    """One fresh-process resource execution measurement with explicit units."""

    seconds: int
    workers: int
    elapsed_seconds: float
    baseline_peak_rss_bytes: int
    peak_rss_bytes: int
    response_bytes: int
    retained_ciphertext_bytes: int
    wav_sha256: str
    retrieval_python_peak_bytes: int


def measure(seconds: int, workers: int) -> Measurement:
    """Run bounded concurrent real renders against one disposable encrypted database."""
    if seconds not in (1, 10) or workers not in (1, 2, 4):
        raise ValueError("Profile cases are limited to 1/10 seconds and 1/2/4 workers")
    if sys.platform != "linux":
        raise RuntimeError("This profile reports Linux ru_maxrss in bytes")
    import sqlite3

    from fluctara.audio.synthesizer import AudioSynthesizer, BinauralParams, stereo_to_wav_bytes
    from fluctara.billing.resource_execution import execute_resource
    from fluctara.billing.resource_ledger import ResourceIntent, ResourceLedger
    from fluctara.billing.resource_results import ResourceResults

    os.environ["FLUCTARA_PHI_ENCRYPTION_KEY"] = secrets.token_hex(32)
    with tempfile.TemporaryDirectory(prefix="fluctara-resource-profile-") as temporary:
        path = str(Path(temporary) / "billing.db")
        ledger, results = ResourceLedger(path), ResourceResults(path, max_stored_bytes=1 << 30)
        barrier = Barrier(workers)

        def render() -> tuple[bytes, str]:
            """Create actual 48kHz/24-bit stereo PCM through the compiled native engine."""
            engine = AudioSynthesizer(48000)
            left, right = engine.binaural(BinauralParams(), seconds)
            return stereo_to_wav_bytes(left, right, 48000, 24), "audio/wav"

        def dispatch(index: int) -> bytes:
            """Synchronise native work while retaining independent persistent admissions."""
            intent = ResourceIntent(
                "profile",
                f"render-{index}",
                "audio_generations",
                "a" * 64,
                "technical-capacity.v1",
                "FREE",
                100,
                200,
                100,
            )
            barrier.wait(timeout=10)
            return execute_resource(ledger, results, intent, now=110, render=render).data

        baseline = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
        started = time.perf_counter()
        try:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                outputs = list(pool.map(dispatch, range(workers)))
            elapsed = time.perf_counter() - started
            peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
            hashes = {hashlib.sha256(output).hexdigest() for output in outputs}
            if len(hashes) != 1:
                raise RuntimeError("Identical native requests produced different retained audio")
            for output in outputs:
                with wave.open(io.BytesIO(output), "rb") as wav:
                    if (
                        wav.getnchannels(),
                        wav.getframerate(),
                        wav.getsampwidth(),
                        wav.getnframes(),
                    ) != (
                        2,
                        48000,
                        3,
                        seconds * 48000,
                    ):
                        raise RuntimeError(
                            "Native retained WAV shape differs from requested output"
                        )
            if ledger.used("profile", "audio_generations", 100, 200) != workers:
                raise RuntimeError("Completed resource accounting does not match actual renders")
            operations, _ = ledger.operations("profile", "audio_generations", limit=1)
            tracemalloc.start()
            try:
                _, recovered = results.read("profile", operations[0].operation_id)
                _, retrieval_peak = tracemalloc.get_traced_memory()
            finally:
                tracemalloc.stop()
            if recovered != outputs[0]:
                raise RuntimeError("Measured retrieval changed the original retained bytes")
            with sqlite3.connect(path) as db:
                stored = db.execute(
                    "SELECT (SELECT SUM(length(CAST(receipt AS BLOB))) FROM resource_results) + "
                    "(SELECT SUM(length(CAST(payload AS BLOB))) FROM resource_result_chunks)"
                ).fetchone()[0]
            return {
                "seconds": seconds,
                "workers": workers,
                "elapsed_seconds": elapsed,
                "baseline_peak_rss_bytes": baseline,
                "peak_rss_bytes": peak,
                "response_bytes": sum(map(len, outputs)),
                "retained_ciphertext_bytes": int(stored),
                "wav_sha256": next(iter(hashes)),
                "retrieval_python_peak_bytes": retrieval_peak,
            }
        finally:
            results.close()
            ledger.close()


def main() -> None:
    """Run fresh-process cases and write one append-only private measurement report."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--case", nargs=2, type=int, metavar=("SECONDS", "WORKERS"))
    args = parser.parse_args()
    if args.case:
        print(json.dumps(measure(*args.case)))
        return
    if args.output is None:
        parser.error("--output is required")
    if args.output.exists():
        parser.error("output already exists; use a new measurement path")
    measurements = []
    for seconds in (1, 10):
        for workers in (1, 2, 4):
            completed = subprocess.run(
                [
                    sys.executable,
                    str(Path(__file__).resolve()),
                    "--case",
                    str(seconds),
                    str(workers),
                ],
                capture_output=True,
                text=True,
                check=True,
                timeout=60,
            )
            measurements.append(json.loads(completed.stdout))
    report = {
        "platform": platform.platform(),
        "python": platform.python_version(),
        "sample_rate": 48000,
        "bit_depth": 24,
        "measurements": measurements,
        "scope": "Native resource execution only; no HTTP, ZIP, model or production qualification",
    }
    descriptor = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as output:
        json.dump(report, output, indent=2)
        output.write("\n")


if __name__ == "__main__":
    main()
