# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test API Orchestrator Wiring
"""Unit tests for the API-layer orchestrator lazy singleton and subsystem wiring.

Covers ``_lazy_orchestrator`` — first-call construction that wires every
subsystem via ``_wire_subsystems`` and the idempotent already-initialised
return — so the REST layer's dependency assembly has a dedicated unit surface.
The route handlers themselves are exercised by the integration route tests;
here the concern is that the singleton wires the pipeline engines exactly once.

Relocated from the dissolved test_new_modules.py bucket (its
``TestPipelineWiring.test_api_lazy_init_wires_subsystems`` was the only unit
cover of this module's wiring) and extended with the idempotency path.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest

import fluctara.api.v1.orchestrator as orch_mod


@pytest.fixture(autouse=True)
def _reset_singleton() -> Iterator[None]:
    """Save and restore the process-wide orchestrator around each test."""
    saved = orch_mod._orchestrator
    orch_mod._orchestrator = None
    yield
    orch_mod._orchestrator = saved


def test_lazy_orchestrator_wires_all_subsystems() -> None:
    """The lazy orchestrator wires every optional subsystem it can import."""
    orch = orch_mod._lazy_orchestrator()
    for attr in (
        "_lazarus",
        "_vibrana",
        "_atlas",
        "_temporal",
        "_sleep",
        "_wellnessai",
        "_predictive",
        "_voiceai",
        "_spaceweather",
        "_cgm",
    ):
        assert getattr(orch, attr) is not None, f"subsystem not wired: {attr}"


def test_lazy_orchestrator_is_idempotent() -> None:
    # The second call returns the same singleton without re-wiring — exercising
    # the already-initialised branch of the lazy getter.
    """A second call returns the same orchestrator without wiring again."""
    first = orch_mod._lazy_orchestrator()
    second = orch_mod._lazy_orchestrator()
    assert first is second
