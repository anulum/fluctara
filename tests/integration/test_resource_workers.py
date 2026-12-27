# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Kernel-owned worker recovery integration
"""Observe live and terminated real processes through the public execution coordinator."""

import select
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fluctara.billing.resource_execution import ResourcePending, reconcile_resource
from fluctara.billing.resource_ledger import ResourceConflict, ResourceLedger, ResourceOperation
from fluctara.billing.resource_results import ResourceResults
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.mark.parametrize("outcome", ["completed", "killed", "replaced-guard"])
def test_kernel_quiescence_controls_abandoned_operation_recovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, outcome: str
) -> None:
    """Live native workers stay charged; only exact-guard death permits absent-result release."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-worker-guard-key")
    path = str(tmp_path / "billing.db")
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", path)
    child = subprocess.Popen(
        [
            sys.executable,
            "-c",
            """
import sys
from fluctara.audio.synthesizer import AudioSynthesizer, BinauralParams, stereo_to_wav_bytes
from fluctara.billing.resource_execution import execute_resource
from fluctara.billing.resource_ledger import ResourceIntent, ResourceLedger
from fluctara.billing.resource_results import ResourceResults
ledger, results = ResourceLedger(sys.argv[1]), ResourceResults(sys.argv[1])
def render():
    left, right = AudioSynthesizer(8000).binaural(BinauralParams(), 0.1)
    wav = stereo_to_wav_bytes(left, right, 8000, 16)
    print('READY', flush=True)
    input()
    return wav, 'audio/wav'
intent = ResourceIntent('owner', 'child', 'audio_generations', 'a'*64,
                        'technical.v1', 'FREE', 100, 200, 1)
execute_resource(ledger, results, intent, now=110, render=render)
results.close()
ledger.close()
""",
            path,
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert child.stdout is not None and child.stdin is not None
        ready, _, _ = select.select([child.stdout], [], [], 20)
        assert ready and child.stdout.readline().strip() == "READY"
        ledger, results = ResourceLedger(path), ResourceResults(path)
        try:
            row = ledger.operations("owner", "audio_generations")[0][0]
            with pytest.raises(ResourcePending, match="still active"):
                reconcile_resource(ledger, results, "owner", row.operation_id)
            assert ledger.used("owner", "audio_generations", 100, 200) == 1
            with pytest.raises(KeyError):
                reconcile_resource(ledger, results, "foreign", row.operation_id)
            if outcome == "killed":
                with TestClient(create_app()) as api:
                    api.headers["Authorization"] = f"Bearer {create_token('owner', _AUTH_SECRET)}"
                    response = api.post(f"/api/v1/audio/operations/{row.operation_id}/reconcile")
                    assert response.status_code == 409, response.text
                    assert response.headers["retry-after"] == "2"
                    assert child.poll() is None
                    assert ledger.get("owner", row.operation_id).status == "started"
                    assert ledger.used("owner", "audio_generations", 100, 200) == 1
            if outcome == "completed":
                child.stdin.write("continue\n")
                child.stdin.flush()
            else:
                child.kill()
            child.wait(timeout=120)
            assert child.returncode == (0 if outcome == "completed" else -9)
            if outcome == "killed":
                with TestClient(create_app()) as api:
                    api.headers["Authorization"] = f"Bearer {create_token('owner', _AUTH_SECRET)}"
                    response = api.post(f"/api/v1/audio/operations/{row.operation_id}/reconcile")
                    assert response.status_code == 200, response.text
                    assert response.json()["status"] == "released"
            if outcome == "replaced-guard":
                guard = Path(path + ".resource-workers.lock")
                guard.rename(tmp_path / "old-worker-guard")
                with pytest.raises(ResourceConflict, match="provenance"):
                    reconcile_resource(ledger, results, "owner", row.operation_id)
                assert ledger.used("owner", "audio_generations", 100, 200) == 1
            else:
                resolved = reconcile_resource(ledger, results, "owner", row.operation_id)
                assert resolved.status == ("succeeded" if outcome == "completed" else "released")
                assert reconcile_resource(ledger, results, "owner", row.operation_id) == resolved
                assert ledger.used("owner", "audio_generations", 100, 200) == int(
                    outcome == "completed"
                )
                if outcome == "completed":
                    assert results.read("owner", row.operation_id)[1].startswith(b"RIFF")
                else:
                    with pytest.raises(KeyError):
                        results.read("owner", row.operation_id)
        finally:
            results.close()
            ledger.close()
    finally:
        if child.poll() is None:
            child.kill()
        child.communicate(timeout=120)


def test_volatile_guard_cannot_authorize_abandoned_worker_recovery() -> None:
    """In-memory dispatch retains its supported path but never supplies durable quiescence."""
    from fluctara.billing.resource_workers import ResourceWorkersBusy, resource_worker_guard

    with resource_worker_guard(":memory:") as identity:
        assert identity == "volatile"
    with (
        pytest.raises(ResourceWorkersBusy, match="Volatile"),
        resource_worker_guard(":memory:", exclusive=True),
    ):
        pytest.fail("Volatile custody must not authorize process recovery")


def test_reconcile_rereads_release_after_exclusive_guard_acquisition(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A release after guard acquisition is returned without a second transition."""
    from contextlib import contextmanager

    from fluctara.billing import resource_execution
    from fluctara.billing.resource_ledger import ResourceIntent
    from fluctara.billing.resource_workers import resource_worker_guard

    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-worker-guard-key")
    path = str(tmp_path / "billing.db")
    ledger, results = ResourceLedger(path), ResourceResults(path)
    intent = ResourceIntent(
        "owner",
        "release-race",
        "audio_generations",
        "a" * 64,
        "technical.v1",
        "FREE",
        100,
        200,
        1,
    )
    operation = ledger.reserve(intent, now=110)
    actual_guard = resource_worker_guard
    released: ResourceOperation | None = None

    @contextmanager
    def observed_guard(storage_path: str, *, exclusive: bool = False) -> Iterator[str]:
        """Inject the competing release after the real exclusive acquisition."""
        nonlocal released
        with actual_guard(storage_path, exclusive=exclusive) as identity:
            if exclusive:
                released = ledger.release("owner", operation.operation_id)
            yield identity

    monkeypatch.setattr(resource_execution, "resource_worker_guard", observed_guard)
    try:
        recovered = reconcile_resource(ledger, results, "owner", operation.operation_id)
        assert released is not None and released.status == "released"
        assert recovered == released
        assert ledger.used("owner", "audio_generations", 100, 200) == 0
    finally:
        results.close()
        ledger.close()


def test_replaced_guard_between_lock_and_identity_check_refuses_dispatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Actual kernel ownership cannot authorize a different filesystem entry after replacement."""
    import fcntl

    from fluctara.billing.resource_workers import ResourceWorkersBusy, resource_worker_guard

    path = tmp_path / "billing.db"
    ledger = ResourceLedger(str(path))
    ledger.close()
    guard = Path(str(path) + ".resource-workers.lock")
    acquire = fcntl.flock

    def replace_after_acquisition(descriptor: int, mode: int) -> None:
        """Perform the real syscall, then inject replacement at its filesystem boundary."""
        acquire(descriptor, mode)
        guard.rename(tmp_path / "held-guard")
        guard.touch(mode=0o600)

    monkeypatch.setattr(fcntl, "flock", replace_after_acquisition)
    with (
        pytest.raises(ResourceWorkersBusy, match="identity changed"),
        resource_worker_guard(str(path)),
    ):
        pytest.fail("A replaced file cannot authorize native work")


def test_exclusive_recovery_guard_refuses_new_native_admission(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """New work cannot enter while recovery owns the database guard, then proceeds normally."""
    from fluctara.audio.synthesizer import AudioSynthesizer, BinauralParams, stereo_to_wav_bytes
    from fluctara.billing.resource_execution import execute_resource
    from fluctara.billing.resource_ledger import ResourceIntent
    from fluctara.billing.resource_workers import resource_worker_guard

    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-worker-guard-key")
    path = str(tmp_path / "billing.db")
    ledger, results = ResourceLedger(path), ResourceResults(path)
    request = ResourceIntent(
        "owner", "guarded", "audio_generations", "a" * 64, "technical.v1", "FREE", 100, 200, 1
    )
    calls = 0

    def render() -> tuple[bytes, str]:
        """Generate real native bytes only after the recovery lock has been released."""
        nonlocal calls
        calls += 1
        left, right = AudioSynthesizer(8000).binaural(BinauralParams(), 0.1)
        return stereo_to_wav_bytes(left, right, 8000, 16), "audio/wav"

    try:
        with resource_worker_guard(path, exclusive=True):
            with pytest.raises(ResourcePending, match="still active"):
                execute_resource(ledger, results, request, now=110, render=render)
            assert calls == 0 and ledger.operations("owner", "audio_generations") == ([], None)
        output = execute_resource(ledger, results, request, now=110, render=render)
        assert calls == 1 and output.data.startswith(b"RIFF")
        assert output.operation.status == "succeeded"
    finally:
        results.close()
        ledger.close()
