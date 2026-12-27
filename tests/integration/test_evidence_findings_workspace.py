# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Actual cookie workspace qualification
"""Qualify the browser fixture through real process, HTTP, SQL and cookie auth."""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from copy import deepcopy
from pathlib import Path
from typing import Any

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def accounts(tmp_path_factory: pytest.TempPathFactory) -> Iterator[list[httpx.Client]]:
    """Launch the exact browser runtime and stop only this owned child process."""
    directory = tmp_path_factory.mktemp("findings-cookie-workspace")
    state = directory / "sessions.json"
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    clients: list[httpx.Client] = []
    with (directory / "runtime.log").open("w") as log:
        process = subprocess.Popen(
            [
                sys.executable,
                str(ROOT / "tests/e2e/serve_evidence_findings_runtime.py"),
                "--state",
                str(state),
                "--port",
                str(port),
            ],
            cwd=ROOT,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.monotonic() + 300
            with httpx.Client(base_url=origin, timeout=300) as probe:
                while time.monotonic() < deadline and process.poll() is None:
                    try:
                        if probe.get("/health").is_success:
                            break
                    except httpx.TransportError:
                        pass
                    time.sleep(0.1)
                else:
                    pytest.fail("Owned real finding fixture did not start")
            for session in json.loads(state.read_text()):
                client = httpx.Client(
                    base_url=origin,
                    timeout=300,
                    cookies={"fl_access": session["token"], "fl_csrf": session["csrf"]},
                    headers={"X-CSRF-Token": session["csrf"]},
                )
                assert client.get("/api/v1/auth/me").json()["id"] == session["user"]["id"]
                clients.append(client)
            assert state.stat().st_mode & 0o777 == 0o600
            yield clients
        finally:
            for client in clients:
                client.close()
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=300)


def content(row: dict[str, Any]) -> dict[str, Any]:
    """Build an explicit new/correction request from actual public content fields."""
    keys = (
        "subject_ref",
        "kind",
        "basis",
        "concern_level",
        "occurred_at",
        "source",
        "evidence_graph",
        "observation",
        "programme",
        "protocol",
        "qualification",
        "setup",
        "delivery_receipt",
        "outcome_registry",
        "claim",
        "contradicts_finding_id",
    )
    return deepcopy({key: row[key] for key in keys})


def test_cookie_workspace_complete_family_and_rights(accounts: list[httpx.Client]) -> None:
    """Cross all eleven operations with real cookie identity and exact CAS receipts."""
    client = accounts[0]
    prefix = "/api/v1/evidence-findings"
    original = client.get(prefix).json()[0]
    graph = client.get("/api/v1/evidence-graphs").json()[0]
    assert client.get(f"/api/v1/evidence-graphs/{graph['graph']['graph_id']}").json() == graph
    request = content(original) | {
        "finding_id": "finding.cookie",
        "idempotency_key": "cookie-whole",
    }
    response = client.post(prefix, json=request)
    assert response.status_code == 201
    first = response.json()
    assert client.post(prefix, json=request).json() == first
    revised = content(first)
    revised["observation"]["reason_code"] = "explicit_cookie_correction"
    revised.update(
        expected_revision=1,
        expected_sha256=first["finding_sha256"],
        correction_reason="cookie_source_review",
    )
    endpoint = f"{prefix}/{first['finding_id']}"
    response = client.post(f"{endpoint}/revisions", json=revised)
    assert response.status_code == 201
    second = response.json()
    assert client.post(f"{endpoint}/revisions", json=revised).status_code == 409
    assert client.get(endpoint).json() == second
    assert client.get(f"{endpoint}/history").json() == [first, second]
    assert client.get(f"{endpoint}/integrity").json()["verified_revisions"] == 2
    assert client.get(f"{endpoint}/export").json()["history"] == [first, second]
    terminal = {
        "expected_revision": 2,
        "expected_sha256": second["finding_sha256"],
        "reason_code": "explicit_withdrawal",
    }
    assert client.post(f"{endpoint}/withdrawals", json=terminal).status_code == 201
    rights_request = content(original) | {
        "finding_id": "finding.cookie-rights",
        "idempotency_key": "cookie-rights",
    }
    rights = client.post(prefix, json=rights_request).json()
    endpoint = f"{prefix}/{rights['finding_id']}"
    terminal.update(expected_revision=1, expected_sha256=rights["finding_sha256"])
    assert client.post(f"{endpoint}/pseudonymisations", json=terminal).status_code == 201
    history = client.get(f"{endpoint}/export").json()["history"]
    assert history[0]["subject_ref"] == original["subject_ref"]
    assert history[1]["subject_ref"] == "subject:" + "0" * 32
    assert client.get(f"{prefix}/impact-summary").json()["mutation_authority"] == "none"
    assert client.get(f"{prefix}/aggregate").json()["suppressed"] is True


def test_cookie_workspace_owner_csrf_and_aggregate(accounts: list[httpx.Client]) -> None:
    """Foreign cookies, missing CSRF and suppressed cells retain real server refusals."""
    alice, bob, cara = accounts
    prefix = "/api/v1/evidence-findings"
    assert bob.get(prefix).json() == []
    assert bob.get(f"{prefix}/finding.alice.0").status_code == 404
    assert bob.get("/api/v1/evidence-graphs").json() == []
    original = alice.get(f"{prefix}/finding.alice.0").json()
    request = content(original) | {"finding_id": "finding.csrf", "idempotency_key": "csrf"}
    headers = alice.headers.copy()
    del alice.headers["X-CSRF-Token"]
    try:
        assert alice.post(prefix, json=request).status_code == 403
    finally:
        alice.headers = headers
    assert alice.get(prefix, params={"limit": 201}).status_code == 422
    report = cara.get(f"{prefix}/aggregate").json()
    assert report["total_findings"] == 10 and report["total_distinct_subjects"] == 10
    for cell in report["cells"]:
        if cell["suppressed"]:
            assert all(
                cell[key] is None
                for key in (
                    "protocol_version",
                    "setup_version",
                    "finding_count",
                    "distinct_subjects",
                    "proportion",
                )
            )
    assert len(cara.get(f"{prefix}/impact-summary").json()["actions"]) == 5
