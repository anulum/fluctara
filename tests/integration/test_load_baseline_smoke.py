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

import asyncio
import json
import re
import secrets
from pathlib import Path

import pytest
from tools import load_baseline as lb
from tools import load_baseline_export as studio

from tests.unit._perf_budget import perf_budget


# Independent real processes so the original HTTP and WebSocket timing budget stays intact.
@pytest.mark.timeout(perf_budget(90.0))
@pytest.mark.parametrize(
    "scenarios",
    [("route_mix", "ws_fanout", "group_session"), ("studio_export",)],
    ids=["http-and-websocket", "studio-export"],
)
def test_a_short_ramp_of_every_scenario_measures_the_real_api(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scenarios: tuple[str, ...]
) -> None:
    """Two real levels per selected scenario produce verified operations and measurements."""
    monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY", raising=False)
    rc = lb.main(
        [
            "--out",
            str(tmp_path),
            "--scenarios",
            ",".join(scenarios),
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
    for name in scenarios:
        assert (tmp_path / f"server_{name}.log").is_file(), name
    report = json.loads((tmp_path / "load_baseline.json").read_text())
    assert report["schema"] == "fluctara.load-baseline.v1"
    assert re.fullmatch(r"[0-9a-f]{40}(\+dirty)?", report["commit"])
    assert report["config"]["server_command"][:3] == ["taskset", "-c", "0"]
    assert not any("SECRET" in k or "KEY" in k for k in report["config"]["environment"])
    assert set(report["scenarios"]) == set(scenarios)
    for name in scenarios:
        levels = report["scenarios"][name]["levels"]
        assert [lv["concurrency"] for lv in levels] == [1, 2], name
        for lv in levels:
            assert lv["operations"] > 0, (name, lv)
            assert lv["errors"] == 0 and lv["throttled"] == 0, (name, lv)
            assert lv["cpu_percent"] > 0 and lv["rss_mib_max"] > 50, (name, lv)
    if scenarios == ("studio_export",):
        assert report["config"]["studio_export"]["settings"] == {"format": "wav", "bit_depth": 16}
        assert report["config"]["studio_export"]["usage_scope"] == "api and renderer process tree"
        assert not list(tmp_path.glob("fluctara-load-*")), "disposable studio storage survived"
    summary = (tmp_path / "load_baseline.md").read_text()
    assert summary.startswith("# Load baseline")
    assert all(f"## {name}" in summary for name in scenarios)


@pytest.mark.timeout(perf_budget(75.0))
def test_a_refused_export_stops_the_real_ramp(tmp_path: Path) -> None:
    """Use the real disabled admission policy and an actual lost process connection."""
    auth_key = secrets.token_hex(32)
    env = {
        **lb.production_env(tmp_path, auth_key, secrets.token_hex(32), secrets.token_hex(32)),
        "FLUCTARA_STUDIO_WRITES_ENABLED": "true",
        "FLUCTARA_STUDIO_EXPORTS_ENABLED": "false",
        "FLUCTARA_STUDIO_EXPORT_ROOT": str(tmp_path / "studio"),
    }
    (account,) = lb.provision_accounts(Path(env["FLUCTARA_AUTH_DB_PATH"]), auth_key, 1)
    server = lb.ServerProcess(env, lb.free_port(), None, tmp_path / "refusal-server.log")
    try:
        server.start()
        with pytest.raises(RuntimeError, match="project preparation returned HTTP 401"):
            asyncio.run(studio.prepare_projects(server.base_url, ["invalid-synthetic-token"]))
        projects = asyncio.run(studio.prepare_projects(server.base_url, [account.token]))
        foreign = studio.ExportProject("invalid-synthetic-token", projects[0].revision)
        refused = lb.Samples()
        asyncio.run(studio.run_exports(server.base_url, [foreign], 0.2, refused))
        assert refused.errors == {"studio export submission: HTTP 401": 1}
        levels = lb.run_ramp(server, [account], studio.SCENARIO, [1, 2], 0.2, 0.0, 1)
        assert [level.concurrency for level in levels] == [1]
        assert levels[0].operations == 0
        assert levels[0].error_reasons == {"studio export unsettled: HTTP 503": 1}
        with pytest.raises(RuntimeError, match="warm-up left an unsettled job"):
            lb.run_ramp(server, [account], studio.SCENARIO, [1], 0.2, 0.2, 1)
    finally:
        server.stop()

    lost = lb.Samples()
    asyncio.run(studio.run_exports(server.base_url, projects, 0.2, lost))
    assert lost.errors == {"studio export unsettled: ConnectError": 1}
