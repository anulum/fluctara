# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Candidate ASGI audio resource memory profile
"""Measure one fresh Linux process through actual ASGI routes and native audio.

Run with --seconds 1 or 10, --workers 1/2/4 and a new private --output JSON path.
The in-process HTTP client, application and retained responses all contribute to
RSS. This is not a TCP/Uvicorn, production-load or general algorithm memory bound.
No production database, credential, provider or external network is used.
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
import sys
import tempfile
import time
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier


def _configure_environment(root: Path) -> None:
    """Confine the fresh profiling process to disposable stores and synthetic credentials."""
    os.environ.update(
        FLUCTARA_PRODUCTION="false",
        FLUCTARA_AUTH_SECRET=secrets.token_hex(32),
        FLUCTARA_PHI_ENCRYPTION_KEY=secrets.token_hex(32),
        FLUCTARA_DB_URL=f"sqlite:///{root}/orm.db",
        FLUCTARA_MAIL_TRANSPORT="sink",
        FLUCTARA_MAIL_ALLOW_REAL_SEND="false",
        FLUCTARA_CAPABILITY_POLICY_MODE="current",
        FLUCTARA_CAPABILITY_POLICY_EFFECTIVE_AT="2026-01-01T00:00:00Z",
        FLUCTARA_RESOURCE_STORAGE_BYTES=str(1 << 30),
    )
    for kind in (
        "",
        "AUTH_",
        "BILLING_",
        "MAIL_",
        "RIGHTS_",
        "DELIVERY_",
        "EVIDENCE_GRAPH_",
        "CLAIM_LIFECYCLE_",
    ):
        os.environ[f"FLUCTARA_{kind}DB_PATH"] = str(root / f"{kind.lower()}state.db")
    for key in (
        "POLAR_ACCESS_TOKEN",
        "STRIPE_SECRET_KEY",
        "FLUCTARA_BILLING_GRANTED_ACCESS",
        "FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS",
    ):
        os.environ.pop(key, None)


def _measure(seconds: int, workers: int) -> dict[str, str | int | float]:
    """Measure admitted HTTP render work and verify retained output without extra usage."""
    from fastapi.testclient import TestClient

    from fluctara.platform.auth import create_token
    from fluctara.server import _AUTH_SECRET, create_app

    with TestClient(create_app()) as client:
        client.headers["Authorization"] = f"Bearer {create_token('http-profile', _AUTH_SECRET)}"
        initial = client.get("/api/v1/audio/usage")
        if initial.status_code != 200 or initial.json()["remaining"] != 100:
            raise RuntimeError("Isolated resource capacity was not initialised")
        barrier = Barrier(workers)

        def dispatch(index: int) -> tuple[bytes, str]:
            """Submit an authenticated render through actual middleware and routes."""
            barrier.wait(timeout=10)
            response = client.post(
                "/api/v1/audio/binaural",
                json={"duration_s": seconds, "sample_rate": 48000, "bit_depth": 24},
                headers={
                    "Idempotency-Key": f"profile-{index}",
                    "X-Fluctara-Account-ID": "http-profile",
                },
            )
            if response.status_code != 200:
                raise RuntimeError(f"Profile render returned HTTP {response.status_code}")
            return response.content, response.headers["x-fluctara-operation-id"]

        baseline = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
        started = time.perf_counter()
        with ThreadPoolExecutor(max_workers=workers) as pool:
            outputs = list(pool.map(dispatch, range(workers)))
        elapsed = time.perf_counter() - started
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
        hashes = {hashlib.sha256(data).hexdigest() for data, _ in outputs}
        if len(hashes) != 1 or len({operation for _, operation in outputs}) != workers:
            raise RuntimeError("Independent native output or operation identity is inconsistent")
        for data, operation in outputs:
            with wave.open(io.BytesIO(data), "rb") as wav:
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
                    raise RuntimeError("Native output does not match requested WAV format")
            recovered = client.get(f"/api/v1/audio/operations/{operation}/result")
            if recovered.status_code != 200 or recovered.content != data:
                raise RuntimeError("Retained HTTP result differs from original native bytes")
        usage = client.get("/api/v1/audio/usage")
        if usage.status_code != 200 or usage.json()["remaining"] != 100 - workers:
            raise RuntimeError("HTTP recovery consumed extra capacity")
        report: dict[str, str | int | float] = {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "seconds": seconds,
            "workers": workers,
            "sample_rate": 48000,
            "bit_depth": 24,
            "elapsed_seconds": elapsed,
            "baseline_peak_rss_bytes": baseline,
            "render_peak_rss_bytes": peak,
            "after_retrieval_peak_rss_bytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            * 1024,
            "response_bytes": sum(len(data) for data, _ in outputs),
            "wav_sha256": next(iter(hashes)),
            "scope": "Real ASGI and client memory; no TCP/production/ZIP/model bound",
        }
    return report


def main() -> None:
    """Run one bounded ASGI profile and preserve its private append-only report."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, choices=(1, 10), required=True)
    parser.add_argument("--workers", type=int, choices=(1, 2, 4), required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if sys.platform != "linux":
        parser.error("Linux ru_maxrss units are required")
    if args.output.exists():
        parser.error("output already exists; choose a new report")
    with tempfile.TemporaryDirectory(prefix="fluctara-http-profile-") as temporary:
        _configure_environment(Path(temporary))
        report = _measure(args.seconds, args.workers)
    descriptor = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as output:
        json.dump(report, output, indent=2)
        output.write("\n")


if __name__ == "__main__":
    main()
