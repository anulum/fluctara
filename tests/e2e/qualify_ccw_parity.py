# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Standalone parity qualification
"""Compare the supported standalone installation with the live Fluctara API."""

import math
import os
from contextlib import chdir
from pathlib import Path

from fastapi.testclient import TestClient

from fluctara.parity import (
    EndpointCase,
    compare_snapshots,
    probe_standalone_import,
    run_endpoint_case,
    run_standalone_endpoint_cases,
)


def test_ccw_health_and_parameter_validation(client: TestClient, tmp_path: Path) -> None:
    """Distinguish equal HTTP codes from different service-specific health semantics."""
    root = Path(os.environ["CCW_ROOT"]).resolve(strict=True)
    python = os.environ["CCW_PYTHON"]
    with chdir(tmp_path):
        probe = probe_standalone_import(root, python_executable=python, timeout_s=90)
        assert probe.importable and probe.route_count > 0, probe.to_dict()
        status = EndpointCase(
            "health", "get", "/health", semantic_paths=("status", "components.ccw_engine")
        )
        validation = EndpointCase(
            "carrier",
            "post",
            "/research/validate-parameters?carrier_hz=440&beat_hz=9",
        )
        # A batch above the single-argument limit, with an invalid final
        # sample in each record to prove receipt up to the reported index.
        signals = tuple(
            EndpointCase(
                f"channel-{i}",
                "POST",
                "/iaf/calibrate/eeg/parity-input",
                json_body={
                    "eeg_data": [math.sin(2 * math.pi * 10 * j / 256) for j in range(800 + i)]
                    + ["invalid"]
                },
            )
            for i in range(10)
        )
        snapshots = run_standalone_endpoint_cases(
            root,
            (status, validation, *signals),
            python_executable=python,
            environment={"CCW_USE_DATABASE": "false"},
            timeout_s=120,
        )
    assert not list(tmp_path.iterdir())
    for index, case in enumerate(signals):
        rejected = snapshots[case.name]
        assert rejected.status_code == 422
        assert rejected.json_body["detail"][0]["loc"] == ["body", "eeg_data", 800 + index]
    assert snapshots["carrier"].status_code == 200
    assert snapshots["carrier"].json_body["carrier_hz"] == 440
    assert snapshots["carrier"].json_body["beat_hz"] == 9
    local = run_endpoint_case(client, status)
    remote = snapshots["health"]
    assert remote.status_code == local.status_code == 200
    comparison = compare_snapshots(status, standalone=remote, fluctara=local)
    assert comparison.status_match and not comparison.passed
    assert comparison.field_results["status"].standalone_value == "healthy"
    assert comparison.field_results["status"].fluctara_value == "ok"
    engine = comparison.field_results["components.ccw_engine"]
    assert engine.fluctara_missing and not engine.standalone_missing
