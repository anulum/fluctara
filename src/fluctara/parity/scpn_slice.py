# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SCPN Behavioural Parity Slice
"""SCPN parity slice runner for CCW standalone and Fluctara."""

from __future__ import annotations

import argparse
import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fluctara.parity.harness import (
    EndpointCase,
    compare_snapshots,
    probe_standalone_import,
    run_endpoint_case,
    run_standalone_endpoint_cases,
)
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.server import create_app

if TYPE_CHECKING:
    from fastapi.testclient import TestClient


def build_scpn_cases() -> tuple[EndpointCase, ...]:
    """Return the first live SCPN comparison slice."""
    return (
        EndpointCase(
            name="scpn-init",
            method="POST",
            path="/api/v3/scpn/init",
            json_body={
                "dt": 0.01,
                "field_pressure": 0.1,
                "noise_amplitude": 0.0,
                "initial_phases": [0.0] * 16,
            },
            semantic_paths=(
                "success",
                "state.time",
                "state.R_global",
                "state.audio_params.entrainment_intensity",
                "state.audio_params.beat_hz",
                "state.audio_params.pulse_hz",
                "state.audio_params.brainwave_band",
            ),
            numeric_tolerance=1.0e-9,
        ),
        EndpointCase(
            name="scpn-state",
            method="GET",
            path="/api/v3/scpn/state",
            semantic_paths=(
                "time",
                "R_global",
                "audio_params.entrainment_intensity",
                "audio_params.beat_hz",
                "audio_params.pulse_hz",
                "audio_params.brainwave_band",
            ),
            numeric_tolerance=1.0e-9,
        ),
        EndpointCase(
            name="scpn-evolve",
            method="POST",
            path="/api/v3/scpn/evolve",
            json_body={"n_steps": 100, "method": "rk4"},
            semantic_paths=(
                "time",
                "R_global",
                "audio_params.entrainment_intensity",
                "audio_params.beat_hz",
                "audio_params.pulse_hz",
                "audio_params.brainwave_band",
            ),
            numeric_tolerance=1.0e-9,
        ),
    )


def run_scpn_slice(
    standalone_root: Path,
    *,
    fluctara_client: TestClient | None = None,
    standalone_python: str | None = None,
    standalone_auth_tier: str | None = "pro",
    scpn_codebase_path: str | None = None,
) -> dict[str, Any]:
    """Run the first SCPN parity slice and return a serialisable report."""
    standalone_probe = probe_standalone_import(
        standalone_root,
        python_executable=standalone_python,
    )
    client = fluctara_client or _default_fluctara_client()
    cases = build_scpn_cases()
    fluctara_environment = (
        {"SCPN_CODEBASE_PATH": scpn_codebase_path} if scpn_codebase_path else None
    )
    with _temporary_environment(fluctara_environment):
        fluctara_snapshots = {case.name: run_endpoint_case(client, case) for case in cases}

    report: dict[str, Any] = {
        "slice": "scpn-live-bridge",
        "standalone_root": str(standalone_root),
        "standalone_python": standalone_python,
        "standalone_auth_tier": standalone_auth_tier,
        "scpn_codebase_path": scpn_codebase_path,
        "standalone_import": standalone_probe.to_dict(),
        "standalone_blocked": not standalone_probe.importable,
        "cases": [case.name for case in cases],
        "fluctara_snapshots": {
            name: snapshot.to_dict() for name, snapshot in fluctara_snapshots.items()
        },
        "comparisons": {},
    }

    if not standalone_probe.importable:
        return report

    standalone_snapshots = run_standalone_endpoint_cases(
        standalone_root,
        cases,
        python_executable=standalone_python,
        auth_tier=standalone_auth_tier,
        environment={"SCPN_CODEBASE_PATH": scpn_codebase_path} if scpn_codebase_path else None,
    )
    report["standalone_snapshots"] = {
        name: snapshot.to_dict() for name, snapshot in standalone_snapshots.items()
    }
    report["comparisons"] = {
        case.name: compare_snapshots(
            case,
            standalone=standalone_snapshots[case.name],
            fluctara=fluctara_snapshots[case.name],
        ).to_dict()
        for case in cases
    }
    report["standalone_blocked"] = False
    return report


@contextmanager
def _temporary_environment(values: dict[str, str] | None) -> Iterator[None]:
    if not values:
        yield
        return

    previous = {key: os.environ.get(key) for key in values}
    os.environ.update(values)
    try:
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def write_report(report: dict[str, Any], output_path: Path) -> None:
    """Write an indented JSON report."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main() -> int:
    """Compare the standalone and embedded SCPN implementations from the command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--standalone-root", required=True, type=Path)
    parser.add_argument("--standalone-python")
    parser.add_argument("--standalone-auth-tier", default="pro")
    parser.add_argument("--scpn-codebase-path")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()

    report = run_scpn_slice(
        args.standalone_root,
        standalone_python=args.standalone_python,
        standalone_auth_tier=args.standalone_auth_tier,
        scpn_codebase_path=args.scpn_codebase_path,
    )
    write_report(report, args.output)
    return 2 if report["standalone_blocked"] else 0


def _default_fluctara_client() -> TestClient:
    from fastapi.testclient import TestClient

    client = TestClient(create_app())
    client.headers["Authorization"] = f"Bearer {create_token('parity_harness', get_auth_secret())}"
    return client


if __name__ == "__main__":
    raise SystemExit(main())
