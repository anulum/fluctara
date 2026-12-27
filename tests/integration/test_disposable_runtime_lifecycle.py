# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Real browser API fixture lifecycle qualification
"""Exercise disposable launcher ownership through actual processes and HTTP."""

from __future__ import annotations

import json
import signal
import socket
import sqlite3
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

import httpx
import pytest

from tests.e2e.disposable_runtime import disposable_runtime, isolate_runtime_environment

ROOT = Path(__file__).resolve().parents[2]
RUNTIMES = (
    ("serve_evidence_findings_runtime.py", "/api/v1/evidence-findings"),
    ("serve_progress_runtime.py", "/api/v1/progress/summary"),
    ("serve_lif_runtime.py", "/api/v1/lif/brainwave-entrainment"),
    ("serve_learn_runtime.py", "/api/v1/learn"),
    ("serve_visual_runtime.py", "/api/v1/programmes"),
    ("serve_membership_runtime.py", "/api/v1/billing/subscription"),
)


@contextmanager
def launch(runtime: str, directory: Path, port: int) -> Iterator[subprocess.Popen[str]]:
    """Start one actual repository CLI and always reap that exact process."""
    with (directory / "runtime.log").open("w", encoding="utf-8") as log:
        process = subprocess.Popen(
            [
                sys.executable,
                str(ROOT / "tests/e2e" / runtime),
                "--state",
                str(directory / "sessions.json"),
                "--port",
                str(port),
            ],
            cwd=ROOT,
            stdout=log,
            stderr=subprocess.STDOUT,
            text=True,
        )
        try:
            yield process
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=120)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=120)


def available_port() -> int:
    """Return an operating-system-selected loopback port for this owned fixture."""
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def wait_ready(process: subprocess.Popen[str], client: httpx.Client) -> None:
    """Use the existing browser caller's 120-second budget for real seeded startup."""
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline and process.poll() is None:
        try:
            if client.get("/health").is_success:
                return
        except httpx.TransportError:
            pass
        time.sleep(0.1)
    pytest.fail("Owned disposable runtime did not become healthy; inspect runtime.log")


@pytest.mark.parametrize(("runtime", "endpoint"), RUNTIMES)
@pytest.mark.parametrize("stop_signal", (signal.SIGTERM, signal.SIGINT))
def test_authenticated_runtime_removes_only_its_state_after_signal(
    runtime: str, endpoint: str, stop_signal: signal.Signals, tmp_path: Path
) -> None:
    """Real auth/domain reads work before graceful stop removes owned SQL and state."""
    sentinel = tmp_path / "unrelated-evidence.txt"
    sentinel.write_bytes(b"preserve this evidence\n")
    port = available_port()
    with launch(runtime, tmp_path, port) as process:
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=120) as client:
            wait_ready(process, client)
            state = tmp_path / "sessions.json"
            assert state.stat().st_mode & 0o777 == 0o600
            payload = json.loads(state.read_text(encoding="utf-8"))
            account = payload[0] if isinstance(payload, list) else payload
            client.cookies.set("fl_access", account["token"])
            client.cookies.set("fl_csrf", account["csrf"])
            identity = client.get("/api/v1/auth/me")
            assert identity.status_code == 200
            assert identity.json()["id"] == account["user"]["id"]
            assert client.get(endpoint).status_code == 200
            databases = [p for p in tmp_path.glob("*/auth.db") if p.is_file()]
            assert len(databases) == 1
            assert list(databases[0].parent.glob("*.db"))
        process.send_signal(stop_signal)
        assert process.wait(timeout=120) == 0
    assert sentinel.read_bytes() == b"preserve this evidence\n"
    assert {p.name for p in tmp_path.iterdir()} == {sentinel.name, "runtime.log"}


@pytest.mark.parametrize(("runtime", "endpoint"), RUNTIMES)
def test_existing_bootstrap_refused_without_overwrite_or_cleanup(
    runtime: str, endpoint: str, tmp_path: Path
) -> None:
    """The actual launcher refuses somebody else's state before seeding an account."""
    state = tmp_path / "sessions.json"
    state.write_bytes(b"existing bootstrap evidence\n")
    with launch(runtime, tmp_path, available_port()) as process:
        assert process.wait(timeout=120) != 0
    assert state.read_bytes() == b"existing bootstrap evidence\n"
    assert {p.name for p in tmp_path.iterdir()} == {"sessions.json", "runtime.log"}


@pytest.mark.parametrize(("runtime", "endpoint"), RUNTIMES)
def test_port_conflict_cleans_created_state_and_preserves_listener(
    runtime: str, endpoint: str, tmp_path: Path
) -> None:
    """A real occupied port refuses startup and unwinds every acquired fixture file."""
    with socket.socket() as occupied:
        occupied.bind(("127.0.0.1", 0))
        occupied.listen()
        port = int(occupied.getsockname()[1])
        with launch(runtime, tmp_path, port) as process:
            assert process.wait(timeout=120) != 0
        assert occupied.getsockname()[1] == port
    assert {p.name for p in tmp_path.iterdir()} == {"runtime.log"}


def test_normal_resource_lifetime_restores_handlers_and_removes_its_files(tmp_path: Path) -> None:
    """The public resource context flushes real state and restores original signal handlers."""
    original = {sig: signal.getsignal(sig) for sig in (signal.SIGTERM, signal.SIGINT)}
    state = tmp_path / "sessions.json"
    with disposable_runtime(state, prefix="normal-browser-") as (stores, output):
        output.write('{"synthetic_fixture":true}\n')
        output.flush()
        with closing(sqlite3.connect(stores / "fixture.db")) as database, database:
            database.execute("CREATE TABLE fixture (value INTEGER NOT NULL)")
            database.execute("INSERT INTO fixture VALUES (1)")
            assert database.execute("SELECT value FROM fixture").fetchone() == (1,)
        assert json.loads(state.read_text()) == {"synthetic_fixture": True}
        assert state.stat().st_mode & 0o777 == 0o600
    assert not state.exists() and not stores.exists()
    assert {sig: signal.getsignal(sig) for sig in original} == original


def test_replaced_bootstrap_remains_with_its_new_owner(tmp_path: Path) -> None:
    """A new inode at the bootstrap path survives the prior fixture's cleanup."""
    state = tmp_path / "sessions.json"
    saved = tmp_path / "moved-evidence.json"
    with disposable_runtime(state, prefix="replaced-browser-") as (stores, output):
        output.write('{"synthetic_fixture":true}\n')
        output.flush()
        state.rename(saved)
        state.write_bytes(b"new owner's evidence\n")
    assert state.read_bytes() == b"new owner's evidence\n"
    assert saved.read_bytes() == b'{"synthetic_fixture":true}\n'
    assert not stores.exists()


def test_removed_bootstrap_does_not_prevent_store_cleanup(tmp_path: Path) -> None:
    """A consumer can remove its bootstrap early without leaving the temporary stores."""
    state = tmp_path / "sessions.json"
    with disposable_runtime(state, prefix="removed-browser-") as (stores, output):
        output.write('{"synthetic_fixture":true}\n')
        output.flush()
        state.unlink()
    assert not state.exists() and not stores.exists()


def test_existing_bootstrap_symlink_preserves_target_and_link(tmp_path: Path) -> None:
    """Exclusive public acquisition refuses a symlink instead of changing its target."""
    target = tmp_path / "retained-evidence.json"
    target.write_bytes(b"existing evidence\n")
    state = tmp_path / "sessions.json"
    state.symlink_to(target)
    with pytest.raises(FileExistsError), disposable_runtime(state, prefix="symlink-browser-"):
        pytest.fail("An existing bootstrap symlink was incorrectly acquired")
    assert state.is_symlink() and target.read_bytes() == b"existing evidence\n"
    assert {p.name for p in tmp_path.iterdir()} == {state.name, target.name}


def test_runtime_environment_isolation_strips_inherited_provider_variables() -> None:
    """Inherited Fluctara and provider variables go, overrides win, other variables stay.

    The returned names are the removed variables that the overrides did not set again, so a
    runtime can report what it dropped from the caller's environment.
    """
    env = {
        "FLUCTARA_AUTH_SECRET": "inherited",
        "FLUCTARA_PORT": "1",
        "STRIPE_API_KEY": "inherited",
        "TERRA_DEV_ID": "inherited",
        "PATH": "/usr/bin",
        "HOME": "/home/x",
    }
    dropped = isolate_runtime_environment(env, {"FLUCTARA_PORT": "8822"})
    assert env == {"FLUCTARA_PORT": "8822", "PATH": "/usr/bin", "HOME": "/home/x"}
    assert dropped == ["FLUCTARA_AUTH_SECRET", "STRIPE_API_KEY", "TERRA_DEV_ID"]
    custom = {"KEEP": "1", "DROP_ME": "x"}
    assert isolate_runtime_environment(custom, {}, prefixes=("DROP_",)) == ["DROP_ME"]
    assert custom == {"KEEP": "1"}
