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
import math
import os
import subprocess
import sys
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import Any, Protocol


class _Response(Protocol):
    """HTTP response data needed to record a snapshot."""

    status_code: int

    @property
    def text(self) -> str:
        """Return the decoded response when the body is not JSON."""
        ...

    def json(self) -> Any:
        """Decode the response body or raise ValueError."""


class _Client(Protocol):
    """Synchronous request interface independent of the optional ASGI transport."""

    def request(self, method: str, url: str, *, json: object) -> _Response:
        """Send one request and return its status and content."""
        ...


@dataclass(frozen=True)
class EndpointCase:
    """HTTP contract plus semantic fields that must match."""

    name: str
    method: str
    path: str
    json_body: dict[str, Any] | None = None
    semantic_paths: tuple[str, ...] = ()
    numeric_tolerance: float = 0.0

    def __post_init__(self) -> None:
        """Reject tolerances that cannot represent a finite absolute error budget."""
        tolerance = self.numeric_tolerance
        if (
            type(tolerance) not in (int, float)
            or tolerance < 0
            or (isinstance(tolerance, float) and not math.isfinite(tolerance))
        ):
            raise ValueError("numeric_tolerance must be a finite nonnegative number")

    def normalised_method(self) -> str:
        """Return the HTTP verb in uppercase for dispatch."""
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
        """Report import diagnostics without serialising an exception object."""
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
        """Keep the HTTP status, body and measured latency in the report."""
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
        """Preserve the distinction between an absent field and JSON null."""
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
        """Require equal HTTP status and a match for every requested field."""
        return self.status_match and all(result.matches for result in self.field_results.values())

    def to_dict(self) -> dict[str, Any]:
        """Include the verdict and the individual field comparisons."""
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

    code = r"""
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
    print("\nFLUCTARA_RESULT " + json.dumps({"importable": True, "route_count": len(app.routes)}))
except BaseException as exc:
    print("\nFLUCTARA_RESULT " + json.dumps({
        "importable": False,
        "route_count": 0,
        "error_type": type(exc).__name__,
        "error_message": str(exc),
        "missing_module": getattr(exc, "name", None) or (
            "python-multipart" if "python-multipart" in str(exc) else None
        ),
        "traceback_tail": traceback.format_exc().splitlines()[-8:],
    }))
"""
    try:
        payload = _run_child(standalone_root, python_executable, code, timeout_s)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return ImportProbe(False, 0, type(exc).__name__, str(exc))
    return ImportProbe(
        importable=bool(payload.get("importable", False)),
        route_count=int(payload.get("route_count", 0)),
        error_type=payload.get("error_type"),
        error_message=payload.get("error_message"),
        missing_module=payload.get("missing_module"),
    )


def run_endpoint_case(client: _Client, case: EndpointCase) -> ResponseSnapshot:
    """Execute one endpoint case against a FastAPI TestClient."""

    start = perf_counter()
    method = case.normalised_method()
    if method not in {"GET", "POST", "PUT", "PATCH", "DELETE"}:
        raise ValueError(f"Unsupported HTTP method: {case.method}")
    response = client.request(
        method, case.path, json=case.json_body if method in {"POST", "PUT", "PATCH"} else None
    )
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

    if len({case.name for case in cases}) != len(cases):
        raise ValueError("Duplicate endpoint case name")
    payload = [
        {
            "name": case.name,
            "method": case.method,
            "path": case.path,
            "json_body": case.json_body,
        }
        for case in cases
    ]
    code = r"""
from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path
from time import perf_counter

from fastapi.testclient import TestClient

root = Path(sys.argv[1]).resolve()
cases = json.load(sys.stdin)
sys.path.insert(0, str(root))
sys.path.insert(0, str(root / "ccw_application"))

module = importlib.import_module("ccw_application.app")
client = TestClient(getattr(module, "app"), raise_server_exceptions=False)
auth_tier = sys.argv[2] or None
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
    if method not in {"GET", "POST", "PUT", "PATCH", "DELETE"}:
        raise ValueError(f"Unsupported HTTP method: {method}")
    data = case.get("json_body") if method in {"POST", "PUT", "PATCH"} else None
    response = client.request(method, case["path"], json=data)
    elapsed_ms = (perf_counter() - start) * 1000.0

    try:
        body = response.json()
    except ValueError:
        body = response.text

    snapshots[case["name"]] = {
        "status_code": response.status_code,
        "json_body": body,
        "elapsed_ms": elapsed_ms,
    }

print("\nFLUCTARA_RESULT " + json.dumps({"snapshots": snapshots}))
"""
    result = _run_child(
        standalone_root,
        python_executable,
        code,
        timeout_s,
        request=json.dumps(payload, allow_nan=False),
        auth_tier=auth_tier,
        environment=environment,
    )
    if "snapshots" not in result:
        message = result["error_message"]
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
    """Compare a requested path, treating absent fields as a mismatch."""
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

    matches = _equivalent(standalone_value, fluctara_value, numeric_tolerance)

    return FieldComparison(
        path=path,
        standalone_value=standalone_value,
        fluctara_value=fluctara_value,
        matches=matches,
    )


def _dig(body: Any, path: str) -> tuple[bool, Any]:
    """Follow dot-separated object keys and retain explicit nulls."""
    current = body
    for part in path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        else:
            return False, None
    return True, current


def _equivalent(left: Any, right: Any, tolerance: float) -> bool:
    """Compare JSON recursively with exact numeric differences and distinct booleans."""
    if type(left) in (int, float) and type(right) in (int, float):
        if any(isinstance(x, float) and not math.isfinite(x) for x in (left, right)):
            return False
        if not tolerance:
            return bool(left == right)
        return abs(Fraction(left) - Fraction(right)) <= tolerance
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(
            _equivalent(value, right[key], tolerance) for key, value in left.items()
        )
    if isinstance(left, list):
        return len(left) == len(right) and all(
            _equivalent(a, b, tolerance) for a, b in zip(left, right, strict=True)
        )
    return bool(left == right)


def _run_child(
    root: Path,
    python: str | None,
    code: str,
    timeout: float,
    *,
    request: str | None = None,
    auth_tier: str | None = None,
    environment: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Isolate relative file writes and read only the tagged child result."""
    executable = python or sys.executable
    command = os.path.abspath(executable) if os.path.dirname(executable) else executable
    with TemporaryDirectory(prefix="fluctara-parity-") as work:
        completed = subprocess.run(
            [command, "-c", code, str(root.resolve()), auth_tier or ""],
            cwd=work,
            input=request,
            check=False,
            capture_output=True,
            text=True,
            env={**os.environ, **(environment or {})},
            timeout=timeout,
        )
    _, marker, record = completed.stdout.rpartition("\nFLUCTARA_RESULT ")
    if completed.returncode == 0 and marker:
        result: dict[str, Any] = json.loads(record.partition("\n")[0])
        return result
    return {
        "error_type": "ImportProbeError",
        "error_message": (completed.stderr or completed.stdout).strip(),
    }
