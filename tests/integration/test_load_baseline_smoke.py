# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Load-baseline harness against the real API
"""A short ramp of every scenario against the API started as production runs it.

The harness launches ``uvicorn fluctara.server:create_app --factory`` with the
production environment in a fresh data directory, provisions accounts, and runs two
levels of each scenario. Every level must complete operations without errors, the
server's CPU and memory must be read, and the report must carry the commit and the
configuration without its secrets.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from tools import load_baseline as lb

from tests.unit._perf_budget import perf_budget


# Three real server lifecycles, account provisioning and two levels per scenario.
@pytest.mark.timeout(perf_budget(90.0))
def test_a_short_ramp_of_every_scenario_measures_the_real_api(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two levels per scenario: operations, no errors, process readings, a full report."""
    monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY", raising=False)
    rc = lb.main(
        [
            "--out",
            str(tmp_path),
            "--levels",
            "1,2",
            "--duration",
            "1.5",
            "--warmup",
            "0.5",
            "--accounts",
            "40",
            "--server-cpus",
            "0",
        ]
    )
    logs = "\n".join(
        f"=== {p.name} ===\n" + p.read_text()[-1000:] for p in sorted(tmp_path.glob("server_*.log"))
    )
    assert rc == 0, logs
    for name in lb.SCENARIOS:
        assert (tmp_path / f"server_{name}.log").is_file(), name
    report = json.loads((tmp_path / "load_baseline.json").read_text())
    assert report["schema"] == "fluctara.load-baseline.v1"
    assert re.fullmatch(r"[0-9a-f]{40}(\+dirty)?", report["commit"])
    assert report["config"]["server_command"][:3] == ["taskset", "-c", "0"]
    assert not any("SECRET" in k or "KEY" in k for k in report["config"]["environment"])
    for name in lb.SCENARIOS:
        levels = report["scenarios"][name]["levels"]
        assert [lv["concurrency"] for lv in levels] == [1, 2], name
        for lv in levels:
            assert lv["operations"] > 0, (name, lv)
            assert lv["errors"] == 0 and lv["throttled"] == 0, (name, lv)
            assert lv["cpu_percent"] > 0 and lv["rss_mib_max"] > 50, (name, lv)
    summary = (tmp_path / "load_baseline.md").read_text()
    assert summary.startswith("# Load baseline")
    assert all(f"## {name}" in summary for name in lb.SCENARIOS)
