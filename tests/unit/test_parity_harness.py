# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Behavioural Parity Harness Tests
"""Tests for executable behaviour-comparison support."""

from __future__ import annotations

import json
import os
import runpy
import subprocess
import sys
from pathlib import Path

import httpx2
import pytest
from fastapi import FastAPI
from fastapi.responses import PlainTextResponse
from fastapi.testclient import TestClient

from fluctara.parity.harness import (
    EndpointCase,
    ImportProbe,
    ResponseSnapshot,
    compare_snapshots,
    probe_standalone_import,
    run_endpoint_case,
    run_standalone_endpoint_cases,
)
from fluctara.parity.scpn_slice import build_scpn_cases, main, run_scpn_slice, write_report

pytestmark = pytest.mark.usefixtures("pro_members")


def test_importing_parity_primitives_does_not_load_the_test_client() -> None:
    """Import the parity API and CLI in a fresh process without loading the transport."""
    script = (
        "import sys; "
        "from fluctara.parity import EndpointCase; "
        "from fluctara.parity.scpn_slice import build_scpn_cases; "
        "assert 'starlette.testclient' not in sys.modules; "
        "assert 'httpx2' not in sys.modules"
    )
    result = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, timeout=300
    )
    assert result.returncode == 0, result.stderr


def test_probe_standalone_import_reports_missing_module(tmp_path: Path) -> None:
    package = tmp_path / "ccw_application"
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "app.py").write_text(
        "import definitely_missing_ccw_dependency\nfrom fastapi import FastAPI\napp = FastAPI()\n",
        encoding="utf-8",
    )

    result = probe_standalone_import(tmp_path)

    assert result.importable is False
    assert result.error_type == "ModuleNotFoundError"
    assert result.missing_module == "definitely_missing_ccw_dependency"
    assert result.route_count == 0
    json.dumps(result.to_dict())


def test_probe_standalone_import_extracts_fastapi_form_dependency(
    tmp_path: Path,
) -> None:
    package = tmp_path / "ccw_application"
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "app.py").write_text(
        "raise RuntimeError('Form data requires \"python-multipart\" to be installed.')\n",
        encoding="utf-8",
    )

    result = probe_standalone_import(tmp_path)

    assert result.importable is False
    assert result.error_type == "RuntimeError"
    assert result.missing_module == "python-multipart"


def test_run_endpoint_case_captures_status_json_and_elapsed_time() -> None:
    app = FastAPI()

    @app.post("/api/v3/scpn/init")
    def initialise_scpn(payload: dict[str, object]) -> dict[str, object]:
        return {"success": True, "state": {"R_global": 1.0, "phases": payload["phases"]}}

    case = EndpointCase(
        name="scpn-init",
        method="POST",
        path="/api/v3/scpn/init",
        json_body={"phases": [0.0] * 16},
        semantic_paths=("success", "state.R_global", "state.phases"),
    )

    with TestClient(app) as client:
        assert isinstance(client, httpx2.Client)
        snapshot = run_endpoint_case(client, case)

    assert snapshot.status_code == 200
    assert snapshot.json_body["state"]["R_global"] == 1.0
    assert snapshot.elapsed_ms >= 0.0
    json.dumps(snapshot.to_dict())


def test_run_standalone_endpoint_cases_executes_in_child_process(tmp_path: Path) -> None:
    package = tmp_path / "ccw_application"
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "app.py").write_text(
        "from fastapi import FastAPI\n"
        "app = FastAPI()\n"
        "@app.post('/api/v3/scpn/evolve')\n"
        "def evolve(payload: dict[str, object]):\n"
        "    return {'time': payload['n_steps'] * 0.01, 'R_global': 0.5}\n",
        encoding="utf-8",
    )
    cases = (
        EndpointCase(
            name="scpn-evolve",
            method="POST",
            path="/api/v3/scpn/evolve",
            json_body={"n_steps": 25},
            semantic_paths=("time", "R_global"),
        ),
    )

    snapshots = run_standalone_endpoint_cases(tmp_path, cases, python_executable=sys.executable)

    assert snapshots["scpn-evolve"].status_code == 200
    assert snapshots["scpn-evolve"].json_body == {"time": 0.25, "R_global": 0.5}
    assert snapshots["scpn-evolve"].elapsed_ms >= 0.0


def test_run_standalone_endpoint_cases_can_request_tier_token(tmp_path: Path) -> None:
    package = tmp_path / "ccw_application"
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "production_security.py").write_text(
        "from dataclasses import dataclass\n"
        "class UserRole:\n"
        "    USER = type('Role', (), {'value': 'user'})()\n"
        "@dataclass\n"
        "class User:\n"
        "    id: str\n"
        "    username: str\n"
        "    roles: list[object]\n"
        "    tier: str\n"
        "def create_access_token(user):\n"
        "    return 'token-for-' + user.tier\n",
        encoding="utf-8",
    )
    (package / "app.py").write_text(
        "from fastapi import FastAPI, Request\n"
        "app = FastAPI()\n"
        "@app.get('/api/v3/scpn/state')\n"
        "def state(request: Request):\n"
        "    return {'authorization': request.headers.get('authorization')}\n",
        encoding="utf-8",
    )
    cases = (
        EndpointCase(
            name="scpn-state",
            method="GET",
            path="/api/v3/scpn/state",
            semantic_paths=("authorization",),
        ),
    )

    snapshots = run_standalone_endpoint_cases(
        tmp_path,
        cases,
        python_executable=sys.executable,
        auth_tier="pro",
    )

    assert snapshots["scpn-state"].json_body["authorization"] == "Bearer token-for-pro"


def test_run_standalone_endpoint_cases_accepts_environment_overrides(tmp_path: Path) -> None:
    package = tmp_path / "ccw_application"
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "app.py").write_text(
        "import os\n"
        "from fastapi import FastAPI\n"
        "app = FastAPI()\n"
        "@app.get('/env')\n"
        "def env_value():\n"
        "    return {'value': os.environ['SCPN_CODEBASE_PATH']}\n",
        encoding="utf-8",
    )
    cases = (EndpointCase(name="env", method="GET", path="/env"),)

    snapshots = run_standalone_endpoint_cases(
        tmp_path,
        cases,
        python_executable=sys.executable,
        environment={"SCPN_CODEBASE_PATH": "/tmp/scpn-codebase"},
    )

    assert snapshots["env"].json_body == {"value": "/tmp/scpn-codebase"}
    assert os.environ.get("SCPN_CODEBASE_PATH") != "/tmp/scpn-codebase"


def test_compare_snapshots_flags_status_mismatch_and_missing_semantic_field() -> None:
    case = EndpointCase(
        name="scpn-state",
        method="GET",
        path="/api/v3/scpn/state",
        semantic_paths=("time", "R_global", "audio_params.binaural_beat_hz"),
    )
    standalone = ResponseSnapshot(
        status_code=200,
        json_body={"time": 0.1, "R_global": 0.75, "audio_params": {"binaural_beat_hz": 10.0}},
        elapsed_ms=2.0,
    )
    fluctara = ResponseSnapshot(
        status_code=503,
        json_body={"time": 0.1, "R_global": 0.75, "audio_params": {}},
        elapsed_ms=3.0,
    )

    comparison = compare_snapshots(case, standalone=standalone, fluctara=fluctara)

    assert comparison.passed is False
    assert comparison.status_match is False
    assert comparison.field_results["time"].matches is True
    assert comparison.field_results["R_global"].matches is True
    assert comparison.field_results["audio_params.binaural_beat_hz"].matches is False
    assert comparison.field_results["audio_params.binaural_beat_hz"].fluctara_missing is True
    json.dumps(comparison.to_dict())


def test_compare_snapshots_rejects_different_numeric_semantics() -> None:
    case = EndpointCase(
        name="scpn-evolve",
        method="POST",
        path="/api/v3/scpn/evolve",
        json_body={"n_steps": 100, "method": "rk4"},
        semantic_paths=("time", "R_global"),
        numeric_tolerance=1.0e-6,
    )
    standalone = ResponseSnapshot(
        status_code=200,
        json_body={"time": 1.0, "R_global": 0.5},
        elapsed_ms=1.0,
    )
    fluctara = ResponseSnapshot(
        status_code=200,
        json_body={"time": 1.0, "R_global": 0.5002},
        elapsed_ms=1.0,
    )

    comparison = compare_snapshots(case, standalone=standalone, fluctara=fluctara)

    assert comparison.status_match is True
    assert comparison.field_results["time"].matches is True
    assert comparison.field_results["R_global"].matches is False
    assert comparison.passed is False


def test_probe_standalone_import_succeeds_for_importable_app(tmp_path: Path) -> None:
    package = tmp_path / "ccw_application"
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "app.py").write_text(
        "from fastapi import FastAPI\n"
        "app = FastAPI()\n"
        "@app.get('/health')\n"
        "def health():\n"
        "    return {'status': 'ok'}\n",
        encoding="utf-8",
    )

    result = probe_standalone_import(tmp_path, python_executable=sys.executable)

    assert result.importable is True
    assert result.error_type is None
    assert result.route_count >= 5


def test_scpn_slice_cases_track_live_semantics() -> None:
    cases = build_scpn_cases()

    assert [case.name for case in cases] == ["scpn-init", "scpn-state", "scpn-evolve"]
    assert cases[0].path == "/api/v3/scpn/init"
    assert "state.R_global" in cases[0].semantic_paths
    assert cases[0].json_body is not None
    assert cases[0].json_body["noise_amplitude"] == 0.0
    assert "audio_params.beat_hz" in cases[2].semantic_paths
    assert "audio_params.pulse_hz" in cases[2].semantic_paths


def test_scpn_slice_report_records_standalone_blocker_and_fluctara_snapshots(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    package = tmp_path / "ccw_application"
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "app.py").write_text(
        "import missing_live_ccw_dependency\n",
        encoding="utf-8",
    )

    app = FastAPI()

    @app.post("/api/v3/scpn/init")
    def initialise_scpn() -> dict[str, object]:
        return {
            "success": True,
            "state": {
                "time": 0.0,
                "R_global": 1.0,
                "audio_params": {"binaural_beat_hz": 10.0},
            },
        }

    @app.get("/api/v3/scpn/state")
    def scpn_state() -> dict[str, object]:
        return {"time": 0.0, "R_global": 1.0, "audio_params": {"binaural_beat_hz": 10.0}}

    @app.post("/api/v3/scpn/evolve")
    def evolve_scpn() -> dict[str, object]:
        return {"time": 1.0, "R_global": 0.9, "audio_params": {"binaural_beat_hz": 9.0}}

    seen_python: dict[str, str | None] = {"python": None}

    def fake_probe(
        standalone_root: Path,
        *,
        python_executable: str | None = None,
    ) -> ImportProbe:
        assert standalone_root == tmp_path
        seen_python["python"] = python_executable
        return ImportProbe(
            importable=False,
            route_count=0,
            error_type="ModuleNotFoundError",
            error_message="No module named missing_live_ccw_dependency",
            missing_module="missing_live_ccw_dependency",
        )

    monkeypatch.setattr("fluctara.parity.scpn_slice.probe_standalone_import", fake_probe)

    report = run_scpn_slice(
        tmp_path,
        fluctara_client=TestClient(app),
        standalone_python="/tmp/ccw-python",
    )

    assert report["standalone_import"]["importable"] is False
    assert report["standalone_import"]["missing_module"] == "missing_live_ccw_dependency"
    assert seen_python["python"] == "/tmp/ccw-python"
    assert report["standalone_blocked"] is True
    assert set(report["fluctara_snapshots"]) == {"scpn-init", "scpn-state", "scpn-evolve"}
    assert report["comparisons"] == {}
    json.dumps(report)


def test_scpn_slice_sets_fluctara_scpn_codebase_path(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    package = tmp_path / "ccw_application"
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "app.py").write_text("import missing_live_ccw_dependency\n", encoding="utf-8")

    app = FastAPI()

    @app.post("/api/v3/scpn/init")
    def initialise_scpn() -> dict[str, object]:
        return {
            "success": True,
            "state": {
                "time": 0.0,
                "R_global": 1.0,
                "audio_params": {"codebase_path": os.environ.get("SCPN_CODEBASE_PATH")},
            },
        }

    @app.get("/api/v3/scpn/state")
    def scpn_state() -> dict[str, object]:
        return {
            "time": 0.0,
            "R_global": 1.0,
            "audio_params": {"codebase_path": os.environ.get("SCPN_CODEBASE_PATH")},
        }

    @app.post("/api/v3/scpn/evolve")
    def evolve_scpn() -> dict[str, object]:
        return {
            "time": 1.0,
            "R_global": 0.9,
            "audio_params": {"codebase_path": os.environ.get("SCPN_CODEBASE_PATH")},
        }

    monkeypatch.delenv("SCPN_CODEBASE_PATH", raising=False)
    monkeypatch.setattr(
        "fluctara.parity.scpn_slice.probe_standalone_import",
        lambda standalone_root, *, python_executable=None: ImportProbe(
            importable=False,
            route_count=0,
            error_type="ModuleNotFoundError",
            error_message="No module named missing_live_ccw_dependency",
            missing_module="missing_live_ccw_dependency",
        ),
    )

    report = run_scpn_slice(
        tmp_path,
        fluctara_client=TestClient(app),
        scpn_codebase_path="/tmp/scpn-codebase",
    )

    assert (
        report["fluctara_snapshots"]["scpn-init"]["json_body"]["state"]["audio_params"][
            "codebase_path"
        ]
        == "/tmp/scpn-codebase"
    )
    assert os.environ.get("SCPN_CODEBASE_PATH") is None


def test_run_endpoint_case_supports_put_patch_delete_plain_text_and_rejects_unknown_method() -> (
    None
):
    """PUT, PATCH, DELETE and non-JSON responses are captured; unknown methods raise ValueError."""
    app = FastAPI()

    @app.put("/item")
    def put_item(payload: dict[str, object]) -> dict[str, object]:
        return {"method": "PUT", "value": payload["v"]}

    @app.patch("/item")
    def patch_item(payload: dict[str, object]) -> dict[str, object]:
        return {"method": "PATCH", "value": payload["v"]}

    @app.delete("/item")
    def delete_item() -> dict[str, object]:
        return {"method": "DELETE"}

    @app.get("/plain", response_class=PlainTextResponse)
    def plain_text() -> str:
        return "not-json-body"

    client = TestClient(app)
    put_snap = run_endpoint_case(
        client, EndpointCase(name="put", method="put", path="/item", json_body={"v": 1})
    )
    patch_snap = run_endpoint_case(
        client, EndpointCase(name="patch", method="patch", path="/item", json_body={"v": 2})
    )
    delete_snap = run_endpoint_case(
        client, EndpointCase(name="delete", method="delete", path="/item")
    )
    plain_snap = run_endpoint_case(client, EndpointCase(name="plain", method="GET", path="/plain"))

    assert put_snap.json_body == {"method": "PUT", "value": 1}
    assert patch_snap.json_body == {"method": "PATCH", "value": 2}
    assert delete_snap.json_body == {"method": "DELETE"}
    assert plain_snap.status_code == 200
    assert plain_snap.json_body == "not-json-body"

    with pytest.raises(ValueError, match="Unsupported HTTP method: OPTIONS"):
        run_endpoint_case(client, EndpointCase(name="bad", method="OPTIONS", path="/item"))


def test_probe_standalone_import_handles_stdout_noise_generic_errors_and_hard_exit(
    tmp_path: Path,
) -> None:
    """Import probe skips non-dict stdout lines, ignores non-multipart errors and catches exits."""
    noisy = tmp_path / "noisy"
    noisy_pkg = noisy / "ccw_application"
    noisy_pkg.mkdir(parents=True)
    (noisy_pkg / "__init__.py").write_text("", encoding="utf-8")
    (noisy_pkg / "app.py").write_text(
        "import sys\n"
        "print('booting standalone app')\n"
        "print('[1, 2, 3]')\n"
        "raise RuntimeError('configuration invalid')\n",
        encoding="utf-8",
    )

    noisy_result = probe_standalone_import(noisy, python_executable=sys.executable)
    assert noisy_result.importable is False
    assert noisy_result.error_type == "RuntimeError"
    assert noisy_result.missing_module is None

    crashed = tmp_path / "crashed"
    crashed_pkg = crashed / "ccw_application"
    crashed_pkg.mkdir(parents=True)
    (crashed_pkg / "__init__.py").write_text("", encoding="utf-8")
    (crashed_pkg / "app.py").write_text(
        "import os, sys\n"
        "print('not-json-banner')\n"
        "print('[1, 2]')\n"
        "sys.stdout.flush()\n"
        "sys.stderr.write('hard exit during import\\n')\n"
        "sys.stderr.flush()\n"
        "os._exit(2)\n",
        encoding="utf-8",
    )

    crashed_result = probe_standalone_import(crashed, python_executable=sys.executable)
    assert crashed_result.importable is False
    assert crashed_result.error_type == "ImportProbeError"
    assert crashed_result.error_message == "hard exit during import"


def test_run_standalone_endpoint_cases_raises_on_child_failure(tmp_path: Path) -> None:
    """A failing standalone child process raises RuntimeError with its diagnostic text."""
    package = tmp_path / "ccw_application"
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "app.py").write_text(
        "from fastapi import FastAPI\napp = FastAPI()\n",
        encoding="utf-8",
    )
    bad_cases = (EndpointCase(name="bad", method="OPTIONS", path="/missing"),)

    with pytest.raises(RuntimeError, match="Standalone endpoint execution failed"):
        run_standalone_endpoint_cases(tmp_path, bad_cases, python_executable=sys.executable)


def test_compare_snapshots_compares_non_numeric_semantic_fields() -> None:
    """Non-numeric fields such as band labels are compared by exact equality."""
    case = EndpointCase(
        name="band-check",
        method="GET",
        path="/api/v3/scpn/state",
        semantic_paths=("status", "band"),
    )
    standalone = ResponseSnapshot(
        status_code=200,
        json_body={"status": "ok", "band": "alpha"},
        elapsed_ms=1.0,
    )
    fluctara = ResponseSnapshot(
        status_code=200,
        json_body={"status": "ok", "band": "theta"},
        elapsed_ms=1.0,
    )

    comparison = compare_snapshots(case, standalone=standalone, fluctara=fluctara)
    assert comparison.status_match is True
    assert comparison.field_results["status"].matches is True
    assert comparison.field_results["band"].matches is False
    assert comparison.passed is False


def _write_scpn_standalone_app(root: Path) -> None:
    package = root / "ccw_application"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "production_security.py").write_text(
        "from dataclasses import dataclass\n"
        "from enum import Enum\n"
        "class UserRole(Enum):\n"
        "    USER = 'user'\n"
        "@dataclass\n"
        "class User:\n"
        "    id: str\n"
        "    username: str\n"
        "    roles: list[UserRole]\n"
        "    tier: str\n"
        "def create_access_token(user: User) -> str:\n"
        "    return f'token-{user.tier}'\n",
        encoding="utf-8",
    )
    (package / "app.py").write_text(
        "from fastapi import FastAPI\n"
        "app = FastAPI()\n"
        "STATE = {\n"
        "    'time': 0.0,\n"
        "    'R_global': 1.0,\n"
        "    'audio_params': {\n"
        "        'entrainment_intensity': 0.5,\n"
        "        'beat_hz': 10.0,\n"
        "        'pulse_hz': 10.0,\n"
        "        'brainwave_band': 'alpha',\n"
        "    },\n"
        "}\n"
        "@app.post('/api/v3/scpn/init')\n"
        "def init_scpn(payload: dict[str, object]) -> dict[str, object]:\n"
        "    return {'success': True, 'state': STATE}\n"
        "@app.get('/api/v3/scpn/state')\n"
        "def state_scpn() -> dict[str, object]:\n"
        "    return STATE\n"
        "@app.post('/api/v3/scpn/evolve')\n"
        "def evolve_scpn(payload: dict[str, object]) -> dict[str, object]:\n"
        "    return STATE\n",
        encoding="utf-8",
    )


def test_run_scpn_slice_compares_importable_standalone_and_restores_existing_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Importable standalone runs full snapshot comparisons and restores prior env values."""
    _write_scpn_standalone_app(tmp_path)
    app = FastAPI()
    state = {
        "time": 0.0,
        "R_global": 1.0,
        "audio_params": {
            "entrainment_intensity": 0.5,
            "beat_hz": 10.0,
            "pulse_hz": 10.0,
            "brainwave_band": "alpha",
        },
    }

    @app.post("/api/v3/scpn/init")
    def init_scpn() -> dict[str, object]:
        return {"success": True, "state": state}

    @app.get("/api/v3/scpn/state")
    def state_scpn() -> dict[str, object]:
        return state

    @app.post("/api/v3/scpn/evolve")
    def evolve_scpn() -> dict[str, object]:
        return state

    monkeypatch.setenv("SCPN_CODEBASE_PATH", "/original/scpn")
    report = run_scpn_slice(
        tmp_path,
        fluctara_client=TestClient(app),
        standalone_python=sys.executable,
        scpn_codebase_path="/override/scpn",
    )

    assert os.environ["SCPN_CODEBASE_PATH"] == "/original/scpn"
    assert report["standalone_blocked"] is False
    assert set(report["standalone_snapshots"]) == {"scpn-init", "scpn-state", "scpn-evolve"}
    assert all(comp["passed"] is True for comp in report["comparisons"].values())


def test_scpn_slice_write_report_cli_main_and_module_entrypoint(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CLI entrypoint writes nested JSON reports and returns 0 when runnable or 2 when blocked."""
    ok_root = tmp_path / "standalone_ok"
    _write_scpn_standalone_app(ok_root)
    ok_out = tmp_path / "reports/ok/scpn_report.json"

    write_report({"hello": "world"}, tmp_path / "reports/direct/out.json")
    assert json.loads((tmp_path / "reports/direct/out.json").read_text(encoding="utf-8")) == {
        "hello": "world"
    }

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "scpn_slice",
            "--standalone-root",
            str(ok_root),
            "--standalone-python",
            sys.executable,
            "--output",
            str(ok_out),
        ],
    )
    assert main() == 0
    ok_report = json.loads(ok_out.read_text(encoding="utf-8"))
    assert ok_report["standalone_blocked"] is False
    assert set(ok_report["fluctara_snapshots"]) == {"scpn-init", "scpn-state", "scpn-evolve"}
    assert ok_report["fluctara_snapshots"]["scpn-init"]["status_code"] == 200

    blocked_root = tmp_path / "standalone_blocked"
    blocked_pkg = blocked_root / "ccw_application"
    blocked_pkg.mkdir(parents=True)
    (blocked_pkg / "__init__.py").write_text("", encoding="utf-8")
    (blocked_pkg / "app.py").write_text("import missing_cli_dep\n", encoding="utf-8")
    blocked_out = tmp_path / "reports/blocked/scpn_report.json"

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "scpn_slice",
            "--standalone-root",
            str(blocked_root),
            "--standalone-python",
            sys.executable,
            "--output",
            str(blocked_out),
        ],
    )
    with monkeypatch.context() as isolated_sys:
        isolated_sys.delitem(sys.modules, "fluctara.parity.scpn_slice", raising=False)
        with pytest.raises(SystemExit) as exc_info:
            runpy.run_module("fluctara.parity.scpn_slice", run_name="__main__")
    assert exc_info.value.code == 2
    blocked_report = json.loads(blocked_out.read_text(encoding="utf-8"))
    assert blocked_report["standalone_blocked"] is True
