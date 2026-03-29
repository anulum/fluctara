# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Federated Engine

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
