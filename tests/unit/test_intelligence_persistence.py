# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Optimiser outcome persistence tests
"""Unit tests for the optimiser outcome store (in-memory persistence path)."""

from __future__ import annotations

from fluctara.intelligence.persistence import OptimizerOutcomeStore


def _store() -> OptimizerOutcomeStore:
    # db=None exercises the in-memory fallback of PersistentEngineMixin.
    return OptimizerOutcomeStore(db=None)


def test_append_then_history_roundtrip() -> None:
    store = _store()
    store.append("alice", "maximize_entrainment", {"beat_frequency": 10.0}, 0.5)
    history = store.history("alice", "maximize_entrainment")
    assert len(history) == 1
    assert history[0]["reward"] == 0.5
    assert history[0]["params"] == {"beat_frequency": 10.0}
    assert history[0]["user_id"] == "alice"


def test_history_filters_by_goal() -> None:
    store = _store()
    store.append("alice", "maximize_entrainment", {}, 0.5)
    store.append("alice", "deep_state", {}, 0.9)
    assert len(store.history("alice", "maximize_entrainment")) == 1
    assert len(store.history("alice", "deep_state")) == 1
    assert store.history("alice", "deep_state")[0]["reward"] == 0.9


def test_history_filters_by_user() -> None:
    store = _store()
    store.append("alice", "deep_state", {}, 0.5)
    store.append("bob", "deep_state", {}, 0.8)
    assert len(store.history("alice", "deep_state")) == 1
    assert store.history("alice", "deep_state")[0]["user_id"] == "alice"
    assert len(store.history("bob", "deep_state")) == 1


def test_history_empty_for_unknown() -> None:
    assert _store().history("nobody", "deep_state") == []


def test_reward_and_params_are_coerced() -> None:
    store = _store()
    store.append("alice", "deep_state", {"x": 1}, 1)  # ints
    rec = store.history("alice", "deep_state")[0]
    assert isinstance(rec["reward"], float)
    assert rec["params"] == {"x": 1}
