# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Orchestrator Registry Wiring
"""Unit tests for the per-account orchestrator registry and its subsystem wiring.

The registry builds one orchestrator per account on first use, wires every subsystem this
build can import, and hands the same instance back to every surface that account uses. Here
the concern is the assembly itself; the route handlers are covered by the integration tests.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest

import fluctara.sessions.registry as registry
from fluctara.atlas.body_atlas import BodyAtlas
from fluctara.biometrics.processing import BiometricsAnalyzer
from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.coherencehealing.simulator import CoherenceHealingSimulator
from fluctara.devices.metabolic.cgm_reports import CGMReportBuilder
from fluctara.evs.scorer import EVSScorer
from fluctara.sacredgeometry.visualizer import SacredGeometryVisualizer
from fluctara.spaceweather.provider import SpaceWeatherProvider
from fluctara.temporal.analyzer import TemporalAnalyzer
from fluctara.voiceai.suite import VoiceAI


@pytest.fixture(autouse=True)
def _empty_registry() -> Iterator[None]:
    """Start and end each test with no orchestrator held."""
    registry.reset()
    yield
    registry.reset()


def test_registry_wires_all_subsystems() -> None:
    """The public registry binds each named subsystem to its actual implementation class."""
    orch = registry.orchestrator_for("account-a")
    for attr, implementation in {
        "_evs": EVSScorer,
        "_bio": BiometricsAnalyzer,
        "_coordinator": ClosedLoopCoordinator,
        "_lazarus": CoherenceHealingSimulator,
        "_vibrana": SacredGeometryVisualizer,
        "_atlas": BodyAtlas,
        "_temporal": TemporalAnalyzer,
        "_voiceai": VoiceAI,
        "_spaceweather": SpaceWeatherProvider,
        "_cgm": CGMReportBuilder,
    }.items():
        assert isinstance(getattr(orch, attr), implementation), f"wrong subsystem: {attr}"


def test_the_same_account_gets_the_same_orchestrator() -> None:
    """A second call returns the account's orchestrator without building another."""
    first = registry.orchestrator_for("account-a")
    second = registry.orchestrator_for("account-a")
    assert first is second


def test_each_account_gets_its_own_orchestrator() -> None:
    """Two accounts never share a session."""
    first = registry.orchestrator_for("account-a")
    other = registry.orchestrator_for("account-b")
    assert first is not other
    assert first._account_id == "account-a"
    assert other._account_id == "account-b"


def test_the_account_keeps_its_own_coordinator() -> None:
    """The wired coordinator is the account's own, the one its closed-loop routes use."""
    from fluctara.closedloop.provider import get_coordinator

    orch = registry.orchestrator_for("account-a")
    assert orch._coordinator is get_coordinator("account-a")
    assert orch._coordinator is not get_coordinator("account-b")


def test_discard_forgets_one_account() -> None:
    """Discarding an account drops its orchestrator and leaves the others alone."""
    first = registry.orchestrator_for("account-a")
    other = registry.orchestrator_for("account-b")
    registry.discard("account-a")
    assert registry.orchestrator_for("account-a") is not first
    assert registry.orchestrator_for("account-b") is other


def test_a_discarded_coordinator_is_rebuilt_and_others_are_untouched() -> None:
    """Discarding or replacing one account's coordinator leaves every other account alone."""
    from fluctara.closedloop.coordinator import ClosedLoopCoordinator
    from fluctara.closedloop.provider import (
        discard_coordinator,
        get_coordinator,
        reset_coordinators,
        set_coordinator,
    )

    reset_coordinators()
    mine = get_coordinator("account-a")
    theirs = get_coordinator("account-b")

    discard_coordinator("account-a")
    assert get_coordinator("account-a") is not mine
    assert get_coordinator("account-b") is theirs

    installed = ClosedLoopCoordinator(base_frequency=12.0)
    set_coordinator("account-a", installed)
    assert get_coordinator("account-a") is installed

    set_coordinator("account-a", None)
    assert get_coordinator("account-a") is not installed
    assert get_coordinator("account-b") is theirs
    reset_coordinators()
