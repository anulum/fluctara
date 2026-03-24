# Fluctara Engine
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

from fluctara.federated.engine import FederatedEngine


def test_create_experiment():
    eng = FederatedEngine()
    exp = eng.create_experiment("Test FL", min_participants=3)
    assert exp is not None


def test_register_participant():
    eng = FederatedEngine()
    p = eng.register_participant("org1", "Hospital A")
    assert p is not None


def test_list_experiments():
    eng = FederatedEngine()
    eng.create_experiment("A")
    eng.create_experiment("B")
    assert len(eng.list_experiments()) == 2
