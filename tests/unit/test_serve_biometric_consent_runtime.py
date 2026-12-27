# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Unit tests for the C3 biometric-consent disposable runtime
"""Verify leftover-state refusal, the seeded stores and accounts, and clean teardown."""

from __future__ import annotations

import json
import os
import signal
import sqlite3
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any

import httpx

from fluctara.safety.flight_recorder import verify_flight_record_bundle
from tests.e2e.serve_biometric_consent_runtime import (
    BYSTANDER_EMAIL,
    DEFAULT_API_PORT,
    DEFAULT_APP_ORIGIN,
    SUBJECT_EMAIL,
    bystander_flight_bundle,
)

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SCRIPT = _REPO_ROOT / "tests" / "e2e" / "serve_biometric_consent_runtime.py"


def _subprocess_env() -> dict[str, str]:
    env = os.environ.copy()
    src_path = str(_REPO_ROOT / "src")
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{src_path}:{existing}" if existing else src_path
    return env


def test_reserved_chain_ports_are_c3s() -> None:
    """C3 uses its reserved pair (8820 API, 3120 static app), apart from C1's 8818 and 3118."""
    assert DEFAULT_API_PORT == 8820
    assert DEFAULT_APP_ORIGIN == "http://localhost:3120"


def test_bystander_flight_bundle_is_a_verified_hash_chain() -> None:
    """The bundle the chain stores for the bystander passes the server's own verifier."""
    bundle = bystander_flight_bundle()
    verify_flight_record_bundle(bundle)
    assert bundle["head_hash"] == bundle["entries"][-1]["entry_hash"]
    assert bundle["entries"][1]["prev_hash"] == bundle["entries"][0]["entry_hash"]


def test_leftover_state_file_is_refused_without_overwriting(tmp_path: Path) -> None:
    """Fail closed with exit code 2 without modifying a pre-existing state file."""
    state_path = tmp_path / "biometric-consent-state.json"
    sentinel = '{"leftover": true}\n'
    state_path.write_text(sentinel, encoding="utf-8")

    result = subprocess.run(
        [sys.executable, str(_SCRIPT), "--state", str(state_path), "--port", "0"],
        cwd=str(_REPO_ROOT),
        env=_subprocess_env(),
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )

    assert result.returncode == 2
    assert "state file already exists" in result.stderr
    assert str(state_path) in result.stderr
    assert state_path.read_text(encoding="utf-8") == sentinel


def test_invalid_app_origin_exits_with_clear_refusal(tmp_path: Path) -> None:
    """Exit with code 2 and leave no state file when --app-origin is not localhost."""
    state_path = tmp_path / "unused-state.json"

    result = subprocess.run(
        [
            sys.executable,
            str(_SCRIPT),
            "--state",
            str(state_path),
            "--port",
            "0",
            "--app-origin",
            "http://127.0.0.1:3120",
        ],
        cwd=str(_REPO_ROOT),
        env=_subprocess_env(),
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )

    assert result.returncode == 2
    assert "localhost origin" in result.stderr
    assert not state_path.exists()


_FLIGHT_FORGETTER = "fluctara.safety.flight_recorder:forget_safety_flight_records"


@contextmanager
def _running(state_path: Path, *extra: str) -> Iterator[dict[str, Any]]:
    """Start the runtime, wait for its state file and /health, and stop it with SIGTERM after."""
    proc = subprocess.Popen(
        [sys.executable, str(_SCRIPT), "--state", str(state_path), "--port", "0", *extra],
        cwd=str(_REPO_ROOT),
        env=_subprocess_env(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = time.monotonic() + 300
        payload: dict[str, Any] | None = None
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                stdout, stderr = proc.communicate(timeout=300)
                raise AssertionError(
                    f"Runtime exited prematurely ({proc.returncode}): {stdout} {stderr}"
                )
            if state_path.is_file() and state_path.stat().st_size > 0:
                try:
                    payload = json.loads(state_path.read_text(encoding="utf-8"))
                    break
                except json.JSONDecodeError:
                    pass
            time.sleep(0.05)
        assert payload is not None, "Timed out waiting for runtime state file"
        assert (state_path.stat().st_mode & 0o777) == 0o600
        api_url = str(payload["api_url"])
        healthy = False
        health_deadline = time.monotonic() + 300.0
        while time.monotonic() < health_deadline:
            try:
                if httpx.get(f"{api_url}/health", timeout=300).status_code == 200:
                    healthy = True
                    break
            except httpx.HTTPError:
                time.sleep(0.05)
        assert healthy, "Runtime /health did not respond 200"
        yield payload
    finally:
        if proc.poll() is None:
            proc.send_signal(signal.SIGTERM)
            proc.communicate(timeout=300)
    assert proc.returncode == 0


def _stored_after_withdrawal(payload: dict[str, Any]) -> tuple[int, int]:
    """Store the bystander's export, withdraw its choice, and return the counts before and after."""
    api_url = str(payload["api_url"])
    bystander = payload["bystander"]
    headers = {"Authorization": f"Bearer {bystander['token']}"}
    stored = httpx.post(
        f"{api_url}/api/v1/closedloop/safety-flight",
        json=bystander["flight_bundle"],
        headers=headers,
        timeout=300,
    )
    assert stored.status_code == 200
    withdrawn = httpx.post(
        f"{api_url}/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC", headers=headers, timeout=300
    )
    assert withdrawn.json() == {"withdrawn": True}
    after = httpx.get(f"{api_url}/api/v1/closedloop/safety-flight", headers=headers, timeout=300)
    return int(stored.json()["stored"]), int(after.json()["stored"])


def test_runtime_seeds_both_accounts_and_cleans_up_on_sigterm(tmp_path: Path) -> None:
    """Seed the subject without and the bystander with the choice; a withdrawal erases; clean up."""
    state_path = tmp_path / "biometric-consent-state.json"
    with _running(state_path) as payload:
        stores = payload["stores"]
        assert set(stores) == {
            "auth_db",
            "runtime_db",
            "rights_db",
            "shared_db",
            "closedloop_state_db",
        }
        temp_dir = Path(str(stores["auth_db"])).parent
        assert {Path(str(path)).parent for path in stores.values()} == {temp_dir}
        assert payload["dropped_forgetter"] is None
        subject_id = str(payload["subject"]["user"]["id"])
        bystander_id = str(payload["bystander"]["user"]["id"])

        with closing(sqlite3.connect(stores["auth_db"])) as conn, conn:
            emails = {row[0] for row in conn.execute("SELECT email FROM users").fetchall()}
        assert emails == {SUBJECT_EMAIL, BYSTANDER_EMAIL}
        with closing(sqlite3.connect(stores["rights_db"])) as conn, conn:
            grants = conn.execute(
                "SELECT subject_id, purpose_id, granted FROM rights_grants ORDER BY sequence"
            ).fetchall()
        assert grants == [(bystander_id, "PUR-BIOMETRIC", 1)]
        assert subject_id not in {row[0] for row in grants}

        assert _stored_after_withdrawal(payload) == (1, 0)

    assert not state_path.exists()
    assert not temp_dir.exists()


def test_a_dropped_forgetter_keeps_its_data_through_a_withdrawal(tmp_path: Path) -> None:
    """The negative control's runtime keeps the export a withdrawal would otherwise erase."""
    state_path = tmp_path / "biometric-consent-state.json"
    with _running(state_path, "--drop-forgetter", _FLIGHT_FORGETTER) as payload:
        assert payload["dropped_forgetter"] == _FLIGHT_FORGETTER
        assert _stored_after_withdrawal(payload) == (1, 1)
    assert not state_path.exists()


def test_a_drop_forgetter_naming_no_forgetter_is_refused(tmp_path: Path) -> None:
    """Exit with code 2 and leave nothing behind when the name is not one of the forgetters."""
    state_path = tmp_path / "unused-state.json"
    result = subprocess.run(
        [
            sys.executable,
            str(_SCRIPT),
            "--state",
            str(state_path),
            "--port",
            "0",
            "--drop-forgetter",
            "fluctara.nowhere:forget_nothing",
        ],
        cwd=str(_REPO_ROOT),
        env=_subprocess_env(),
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert result.returncode == 2
    assert "is not a biometric forgetter" in result.stderr
    assert not state_path.exists()
    assert [entry.name for entry in tmp_path.iterdir()] == []
