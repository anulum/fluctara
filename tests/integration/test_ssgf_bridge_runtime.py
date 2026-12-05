# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SSGF compiled bridge contract
"""Exercise the public bridge's actual compiled values, bounds and retained state."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import asdict

import pytest

from fluctara.platform.account_state import AccountState
from fluctara.scpn.ssgf import _HAS_RUST, SSGFBridge
from fluctara.scpn.ssgf_contract import SSGFRefusal

pytestmark = pytest.mark.skipif(not _HAS_RUST, reason="actual compiled SSGF required")


@pytest.mark.parametrize("seed", [0, 7, 42, (1 << 64) - 1])
def test_public_bridge_preserves_exact_native_log_and_audio_projection(seed: int) -> None:
    """Partitioned advancement matches the actual native counterpart field for field."""
    from fluctara_engine import RustSSGFEngine

    bridge = SSGFBridge(seed=seed)
    direct = RustSSGFEngine(seed=seed)
    for count in (1, 4):
        actual = [asdict(row) for row in bridge.step(count)]
        expected: Sequence[Mapping[str, object]] = direct.run(count)
        assert actual == [{key: row[key] for key in actual[0]} for row in expected]
        assert bridge.audio_mapping() == direct.audio_mapping()
    assert bridge.step_count == 5
    assert bridge.r_global == direct.r_global()
    assert bridge.state() == {"step_count": 5, "r_global": direct.r_global()}


@pytest.mark.parametrize("count", [0, -1, 101, True])
def test_invalid_public_work_preserves_existing_geometry(count: int) -> None:
    """Public bridge callers get typed invalid_step before numerical state changes."""
    bridge = SSGFBridge()
    bridge.step()
    previous = bridge.audio_mapping()
    with pytest.raises(SSGFRefusal) as refusal:
        bridge.step(count)
    assert refusal.value.code == "invalid_step"
    assert bridge.step_count == 1 and bridge.audio_mapping() == previous


@pytest.mark.parametrize("dimension", [8, 17])
def test_public_noncanonical_initialization_is_authored(dimension: int) -> None:
    """Direct ordinary dimension mistakes get fixed typed initialisation refusal."""
    with pytest.raises(SSGFRefusal) as refusal:
        SSGFBridge(n=dimension)
    assert refusal.value.code == "invalid_init"
    assert str(dimension) not in refusal.value.message


def test_finite_boundary_configuration_and_full_atomic_advance() -> None:
    """Real compiled boundary parameters retain finite logs/audio through the full limit."""
    bridge = SSGFBridge(lr_z=1.0, noise_amp=1.0, n_micro=100)
    for _ in range(2):
        result = bridge.advance(100)
        assert len(result["logs"]) == 100 and result["audio_mapping"] == bridge.audio_mapping()
        assert all(
            not isinstance(value, float) or math.isfinite(value)
            for value in result["audio_mapping"].values()
        )
    with pytest.raises(SSGFRefusal) as refusal:
        bridge.advance()
    assert refusal.value.code == "session_limit" and bridge.step_count == 200


def test_existing_bounded_registry_evicts_actual_compiled_engines() -> None:
    """The shared public account container bounds real engines without a second store."""
    accounts = AccountState(SSGFBridge, max_accounts=2, idle_seconds=0.01)
    first = accounts.get("first")
    first.step()
    accounts.get("second")
    accounts.get("third")
    assert len(accounts) == 2
    assert accounts.get("first").step_count == 0
    from time import sleep

    sleep(0.02)
    assert len(accounts) == 0
