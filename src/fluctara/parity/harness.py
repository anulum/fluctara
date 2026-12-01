# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Behavioural Parity Harness
"""Executable comparison primitives for CCW-to-Fluctara parity checks."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from time import perf_counter
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from fastapi.testclient import TestClient


@dataclass(frozen=True)
class EndpointCase:
    """HTTP contract plus semantic fields that must match."""

    name: str
    method: str
    path: str
    json_body: dict[str, Any] | None = None
    semantic_paths: tuple[str, ...] = ()
    numeric_tolerance: float = 0.0

    def normalised_method(self) -> str:
        return self.method.upper()


@dataclass(frozen=True)
class ImportProbe:
    """Result of importing the standalone FastAPI application in isolation."""

    importable: bool
    route_count: int
    error_type: str | None = None
    error_message: str | None = None
    missing_module: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "importable": self.importable,
            "route_count": self.route_count,
            "error_type": self.error_type,
            "error_message": self.error_message,
            "missing_module": self.missing_module,
        }


@dataclass(frozen=True)
class ResponseSnapshot:
    """Serializable HTTP response snapshot used for semantic comparison."""

    status_code: int
    json_body: Any
    elapsed_ms: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "status_code": self.status_code,
            "json_body": self.json_body,
            "elapsed_ms": self.elapsed_ms,
        }


@dataclass(frozen=True)
class FieldComparison:
    """One semantic field comparison."""

    path: str
    standalone_value: Any = None
    fluctara_value: Any = None
    standalone_missing: bool = False
    fluctara_missing: bool = False
    matches: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "standalone_value": self.standalone_value,
            "fluctara_value": self.fluctara_value,
            "standalone_missing": self.standalone_missing,
            "fluctara_missing": self.fluctara_missing,
            "matches": self.matches,
        }


@dataclass(frozen=True)
class EndpointComparison:
    """Comparison result for one parity case."""

    case_name: str
    path: str
    status_match: bool
    field_results: dict[str, FieldComparison] = field(default_factory=dict)

    @property
    def passed(self) -> bool:
        return self.status_match and all(result.matches for result in self.field_results.values())

    def to_dict(self) -> dict[str, Any]:
        return {
            "case_name": self.case_name,
            "path": self.path,
            "passed": self.passed,
            "status_match": self.status_match,
            "field_results": {
                path: result.to_dict() for path, result in self.field_results.items()
            },
        }


def probe_standalone_import(
    standalone_root: Path,
    *,
    python_executable: str | None = None,
    timeout_s: float = 20.0,
) -> ImportProbe:
    """Import ``ccw_application.app`` in a child process and report blockers."""

    executable = python_executable or sys.executable
    code = """
from __future__ import annotations

import importlib
import json
import sys
import traceback
from pathlib import Path

root = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(root))
sys.path.insert(0, str(root / "ccw_application"))

try:
    module = importlib.import_module("ccw_application.app")
    app = getattr(module, "app")
    print(json.dumps({"importable": True, "route_count": len(app.routes)}))
except BaseException as exc:
    print(json.dumps({
        "importable": False,
        "route_count": 0,
        "error_type": type(exc).__name__,
        "error_message": str(exc),
        "missing_module": getattr(exc, "name", None),
        "traceback_tail": traceback.format_exc().splitlines()[-8:],
    }))
"""
    completed = subprocess.run(
        [executable, "-c", code, str(standalone_root)],
        check=False,
        capture_output=True,
        text=True,
        timeout=timeout_s,
    )
    payload = _last_json_line(completed.stdout)
    if payload is None:
        return ImportProbe(
            importable=False,
            route_count=0,
            error_type="ImportProbeError",
            error_message=(completed.stderr or completed.stdout).strip(),
        )

    return ImportProbe(
        importable=bool(payload["importable"]),
        route_count=int(payload["route_count"]),
        error_type=payload.get("error_type"),
        error_message=payload.get("error_message"),
        missing_module=payload.get("missing_module")
        or _extract_missing_module(payload.get("error_message")),
    )


def run_endpoint_case(client: TestClient, case: EndpointCase) -> ResponseSnapshot:
    """Execute one endpoint case against a FastAPI TestClient."""

    start = perf_counter()
    method = case.normalised_method()
    if method == "GET":
        response = client.get(case.path)
    elif method == "POST":
        response = client.post(case.path, json=case.json_body)
    elif method == "PUT":
        response = client.put(case.path, json=case.json_body)
    elif method == "PATCH":
        response = client.patch(case.path, json=case.json_body)
    elif method == "DELETE":
        response = client.delete(case.path)
    else:
        raise ValueError(f"Unsupported HTTP method: {case.method}")
    elapsed_ms = (perf_counter() - start) * 1000.0

    try:
        body: Any = response.json()
    except ValueError:
        body = response.text

    return ResponseSnapshot(
        status_code=response.status_code,
        json_body=body,
        elapsed_ms=elapsed_ms,
    )


def run_standalone_endpoint_cases(
    standalone_root: Path,
    cases: tuple[EndpointCase, ...],
    *,
    python_executable: str | None = None,
    auth_tier: str | None = None,
    environment: dict[str, str] | None = None,
    timeout_s: float = 60.0,
) -> dict[str, ResponseSnapshot]:
    """Execute endpoint cases against standalone in a child process."""

    executable = python_executable or sys.executable
    payload = [
        {
            "name": case.name,
            "method": case.method,
            "path": case.path,
            "json_body": case.json_body,
        }
        for case in cases
    ]
    code = """
from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path
from time import perf_counter

from fastapi.testclient import TestClient

root = Path(sys.argv[1]).resolve()
cases = json.loads(sys.argv[2])
sys.path.insert(0, str(root))
sys.path.insert(0, str(root / "ccw_application"))

module = importlib.import_module("ccw_application.app")
client = TestClient(getattr(module, "app"), raise_server_exceptions=False)
auth_tier = sys.argv[3] or None
if auth_tier:
    security = importlib.import_module("ccw_application.production_security")
    user = security.User(
        id="parity-harness",
        username="parity-harness",
        roles=[security.UserRole.USER],
        tier=auth_tier,
    )
    client.headers["Authorization"] = "Bearer " + security.create_access_token(user)
snapshots = {}
for case in cases:
    start = perf_counter()
    method = case["method"].upper()
    if method == "GET":
        response = client.get(case["path"])
    elif method == "POST":
        response = client.post(case["path"], json=case.get("json_body"))
    elif method == "PUT":
        response = client.put(case["path"], json=case.get("json_body"))
    elif method == "PATCH":
        response = client.patch(case["path"], json=case.get("json_body"))
    elif method == "DELETE":
        response = client.delete(case["path"])
    else:
        raise ValueError(f"Unsupported HTTP method: {method}")

    try:
        body = response.json()
    except ValueError:
        body = response.text

    snapshots[case["name"]] = {
        "status_code": response.status_code,
        "json_body": body,
        "elapsed_ms": (perf_counter() - start) * 1000.0,
    }

print(json.dumps({"snapshots": snapshots}))
"""
    completed = subprocess.run(
        [executable, "-c", code, str(standalone_root), json.dumps(payload), auth_tier or ""],
        check=False,
        capture_output=True,
        env=_child_environment(environment),
        text=True,
        timeout=timeout_s,
    )
    result = _last_json_line(completed.stdout)
    if completed.returncode != 0 or result is None:
        message = (completed.stderr or completed.stdout).strip()
        raise RuntimeError(f"Standalone endpoint execution failed: {message}")

    snapshots = result["snapshots"]
    return {
        name: ResponseSnapshot(
            status_code=int(snapshot["status_code"]),
            json_body=snapshot["json_body"],
            elapsed_ms=float(snapshot["elapsed_ms"]),
        )
        for name, snapshot in snapshots.items()
    }


def _child_environment(overrides: dict[str, str] | None) -> dict[str, str] | None:
    if not overrides:
        return None
    environment = os.environ.copy()
    environment.update(overrides)
    return environment


def compare_snapshots(
    case: EndpointCase,
    *,
    standalone: ResponseSnapshot,
    fluctara: ResponseSnapshot,
) -> EndpointComparison:
    """Compare status and selected semantic fields for one endpoint."""

    return EndpointComparison(
        case_name=case.name,
        path=case.path,
        status_match=standalone.status_code == fluctara.status_code,
        field_results={
            path: _compare_field(
                path=path,
                standalone_body=standalone.json_body,
                fluctara_body=fluctara.json_body,
                numeric_tolerance=case.numeric_tolerance,
            )
            for path in case.semantic_paths
        },
    )


def _compare_field(
    *,
    path: str,
    standalone_body: Any,
    fluctara_body: Any,
    numeric_tolerance: float,
) -> FieldComparison:
    standalone_found, standalone_value = _dig(standalone_body, path)
    fluctara_found, fluctara_value = _dig(fluctara_body, path)
    if not standalone_found or not fluctara_found:
        return FieldComparison(
            path=path,
            standalone_value=standalone_value,
            fluctara_value=fluctara_value,
            standalone_missing=not standalone_found,
            fluctara_missing=not fluctara_found,
            matches=False,
        )

    if _numbers(standalone_value, fluctara_value):
        matches = abs(float(standalone_value) - float(fluctara_value)) <= numeric_tolerance
    else:
        matches = standalone_value == fluctara_value

    return FieldComparison(
        path=path,
        standalone_value=standalone_value,
        fluctara_value=fluctara_value,
        matches=matches,
    )


def _dig(body: Any, path: str) -> tuple[bool, Any]:
    current = body
    for part in path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        else:
            return False, None
    return True, current


def _numbers(left: Any, right: Any) -> bool:
    return isinstance(left, int | float) and isinstance(right, int | float)


def _last_json_line(text: str) -> dict[str, Any] | None:
    for line in reversed(text.splitlines()):
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return value
    return None


def _extract_missing_module(message: str | None) -> str | None:
    if not message:
        return None
    if "python-multipart" in message:
        return "python-multipart"
    return None
