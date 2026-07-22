# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Closed-Loop Compatibility Owner-Scoping Tests
"""The owner-map factories for the closed-loop orchestrator and the ARSIS bridge.

These lock the isolation boundary at the service layer: distinct owners resolve
distinct instances, ``owner=None`` keeps a single shared instance (byte-unchanged
for direct/unit callers), and a per-owner bridge sits on the same-owner
orchestrator — so the bridge's server-side automation never crosses tenants.
"""

from __future__ import annotations

from typing import Any

import pytest

from fluctara.closedloop import compat as clc
from fluctara.intelligence import arsis_closedloop_compat as arc


@pytest.fixture(autouse=True)
def _reset_singletons() -> Any:
    def clear() -> None:
        for bridge in list(arc._bridges.values()):
            bridge.stop()
        arc._bridges.clear()
        clc._orchestrators.clear()

    clear()
    yield
    clear()


class TestOrchestratorOwnerMap:
    def test_owner_none_returns_a_single_shared_instance(self) -> None:
        """The R61 opt-in: owner=None is one shared orchestrator, so a direct
        caller sees the same instance every time (legacy behaviour)."""
        first = clc.get_closedloop_compat_orchestrator()
        second = clc.get_closedloop_compat_orchestrator()
        assert first is second
        assert clc.get_closedloop_compat_orchestrator(None) is first

    def test_distinct_owners_get_distinct_orchestrators(self) -> None:
        alice = clc.get_closedloop_compat_orchestrator("alice")
        bob = clc.get_closedloop_compat_orchestrator("bob")
        assert alice is not bob
        # each owner reads back their own instance stably.
        assert clc.get_closedloop_compat_orchestrator("alice") is alice
        assert clc.get_closedloop_compat_orchestrator("bob") is bob

    def test_create_replaces_only_the_named_owner(self) -> None:
        """A user restarting their loop (create_...) replaces their own instance
        without touching any other owner's — the loop-wipe vector is closed."""
        alice = clc.create_closedloop_compat_orchestrator(aggressiveness=0.6, owner="alice")
        bob = clc.create_closedloop_compat_orchestrator(aggressiveness=0.5, owner="bob")
        assert alice is not bob

        alice_restarted = clc.create_closedloop_compat_orchestrator(owner="alice")
        assert alice_restarted is not alice  # alice's own instance was replaced
        assert clc.get_closedloop_compat_orchestrator("bob") is bob  # bob untouched


class TestBridgeOwnerMap:
    def test_owner_none_returns_a_single_shared_bridge(self) -> None:
        first = arc.get_arsis_closedloop_bridge()
        second = arc.get_arsis_closedloop_bridge()
        assert first is second
        assert first._owner is None

    def test_distinct_owners_get_distinct_bridges(self) -> None:
        alice = arc.get_arsis_closedloop_bridge("alice")
        bob = arc.get_arsis_closedloop_bridge("bob")
        assert alice is not bob
        assert alice._owner == "alice"
        assert bob._owner == "bob"

    def test_bridge_sits_on_the_same_owner_orchestrator(self) -> None:
        """The design coupling that keeps the full-auto path working: a per-owner
        bridge initialises onto that owner's orchestrator — not the shared one."""
        bridge = arc.get_arsis_closedloop_bridge("alice")
        bridge.initialize()  # binds _closedloop; does not spawn a monitor thread
        assert bridge._closedloop is clc.get_closedloop_compat_orchestrator("alice")
        # and never onto another owner's or the legacy shared loop.
        assert bridge._closedloop is not clc.get_closedloop_compat_orchestrator("bob")
        assert bridge._closedloop is not clc.get_closedloop_compat_orchestrator(None)

    def test_owner_none_bridge_sits_on_the_owner_none_orchestrator(self) -> None:
        bridge = arc.get_arsis_closedloop_bridge()
        bridge.initialize()
        assert bridge._closedloop is clc.get_closedloop_compat_orchestrator(None)
