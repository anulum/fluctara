# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Lazarus session continuity
"""Exercise simulation continuity through fresh ORM sessions and simulator instances."""

from __future__ import annotations

from collections.abc import Iterator

import numpy as np
import pytest
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session

from fluctara.coherencehealing import CoherenceHealingSimulator
from fluctara.coherencehealing.persistence import (
    LazarusSessionStore,
    PersistedHealingSessions,
    forget_coherence_healing_biometrics,
)
from fluctara.coherencehealing.simulator import (
    UnknownHealingTargetError,
    reset_shared_engine,
    shared_engine,
)
from fluctara.db.models import Base


@pytest.fixture
def database() -> Iterator[Engine]:
    """Keep a real SQLite database alive across independent ORM sessions."""
    engine = create_engine("sqlite://")
    try:
        Base.metadata.create_all(engine)
        yield engine
    finally:
        engine.dispose()


def test_restarted_simulation_tracks_an_uninterrupted_session(database: Engine) -> None:
    """Restoring all phases and layer weights reproduces the next model step."""
    owner = "continuity"
    reference = CoherenceHealingSimulator()
    expected = reference.create_session("emotional_balance", owner=owner)
    with Session(database) as db:
        service = PersistedHealingSessions(CoherenceHealingSimulator(), db)
        original = service.start("emotional_balance", owner)
        for coherence in (0.3, 0.5, 0.8):
            assert service.update(0.02, coherence, owner) == reference.update(
                0.02, coherence, owner
            )

    with Session(database) as db:
        resumed = CoherenceHealingSimulator()
        service = PersistedHealingSessions(resumed, db)
        actual = service.get(owner)
        assert actual is not None and actual.session_id == original.session_id
        assert actual.started_at_wall == original.started_at_wall
        assert actual.layers == original.layers
        assert actual.epigenetic_markers == original.epigenetic_markers
        assert service.update(0.01, 0.6, owner) == reference.update(0.01, 0.6, owner)
        assert actual.epigenetic_markers == pytest.approx(expected.epigenetic_markers)
        np.testing.assert_allclose(
            [layer.activation for layer in actual.layers],
            [layer.activation for layer in expected.layers],
            rtol=0,
            atol=1e-12,
        )
        assert service.stop(owner)["session_id"] == original.session_id

    with Session(database) as db:
        service = PersistedHealingSessions(CoherenceHealingSimulator(), db)
        assert service.update(0.01, 0.5, owner) == {"error": "no active session"}
        assert LazarusSessionStore(db).load(owner) is None


def test_forgetting_an_owner_clears_both_copies_and_preserves_the_other(database: Engine) -> None:
    """A second owner can resume after erasure and a process-local reset."""
    try:
        with Session(database) as db:
            service = PersistedHealingSessions(shared_engine(), db)
            service.start("stress_reduction", "one")
            other = service.start("longevity", "two")
            assert forget_coherence_healing_biometrics("one", db) == 2
            assert forget_coherence_healing_biometrics("one", db) == 0
            assert service.get("one") is None
            assert shared_engine().phases_of("one") is None
            assert service.get("two") is other

        reset_shared_engine()
        with Session(database) as db:
            restarted = PersistedHealingSessions(shared_engine(), db)
            assert restarted.get("one") is None
            assert restarted.stop("two")["session_id"] == other.session_id
    finally:
        reset_shared_engine()


def test_unknown_target_keeps_the_previous_session(database: Engine) -> None:
    """An invalid replacement must leave the live and persisted sessions intact."""
    with Session(database) as db:
        service = PersistedHealingSessions(CoherenceHealingSimulator(), db)
        current = service.start("stress_reduction", "owner")
        with pytest.raises(UnknownHealingTargetError, match="target must be one of"):
            service.start("absent", "owner")
        assert service.get("owner") is current
    with Session(database) as db:
        restored = PersistedHealingSessions(CoherenceHealingSimulator(), db).get("owner")
        assert restored is not None and restored.session_id == current.session_id
