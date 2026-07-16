# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Federated

from __future__ import annotations

import random

from fluctara import dp
from fluctara.federated.coordinator import FederatedCoordinator


def test_register_participant():
    eng = FederatedCoordinator()
    p = eng.register_participant("u1", "Node A", data_samples=100)
    assert p.participant_id
    assert p.status == "active"
    assert p.data_samples == 100


def test_get_participant():
    eng = FederatedCoordinator()
    p = eng.register_participant("u1", "Node A")
    result = eng.get_participant(p.participant_id)
    assert result is not None
    assert eng.get_participant("nonexistent") is None


def test_list_participants():
    eng = FederatedCoordinator()
    eng.register_participant("u1", "A")
    eng.register_participant("u2", "B")
    all_p = eng.list_participants()
    assert len(all_p) == 2


def test_revoke_participant():
    eng = FederatedCoordinator()
    p = eng.register_participant("u1", "A")
    assert eng.revoke_participant(p.participant_id) is True
    result = eng.get_participant(p.participant_id)
    assert result["status"] == "revoked"


def test_create_experiment():
    eng = FederatedCoordinator()
    exp = eng.create_experiment("Sleep Study", epsilon_total=5.0)
    assert exp.experiment_id
    assert exp.dp_budget.epsilon_total == 5.0


def test_get_experiment():
    eng = FederatedCoordinator()
    exp = eng.create_experiment("Test")
    result = eng.get_experiment(exp.experiment_id)
    assert result is not None
    assert eng.get_experiment("nonexistent") is None


def test_join_experiment():
    eng = FederatedCoordinator()
    p = eng.register_participant("u1", "Node A")
    exp = eng.create_experiment("Test")
    assert eng.join_experiment(exp.experiment_id, p.participant_id) is True
    result = eng.get_experiment(exp.experiment_id)
    assert p.participant_id in result["participant_ids"]


def test_start_round_requires_min_participants():
    eng = FederatedCoordinator()
    p1 = eng.register_participant("u1", "A")
    exp = eng.create_experiment("Test", min_participants=2)
    eng.join_experiment(exp.experiment_id, p1.participant_id)
    assert eng.start_round(exp.experiment_id) is None


def test_start_round_success():
    eng = FederatedCoordinator()
    p1 = eng.register_participant("u1", "A")
    p2 = eng.register_participant("u2", "B")
    exp = eng.create_experiment("Test", min_participants=2)
    eng.join_experiment(exp.experiment_id, p1.participant_id)
    eng.join_experiment(exp.experiment_id, p2.participant_id)
    rnd = eng.start_round(exp.experiment_id)
    assert rnd is not None
    assert rnd.status == "collecting"
    assert rnd.round_number == 1


def test_submit_update():
    eng = FederatedCoordinator()
    p1 = eng.register_participant("u1", "A")
    p2 = eng.register_participant("u2", "B")
    exp = eng.create_experiment("Test")
    eng.join_experiment(exp.experiment_id, p1.participant_id)
    eng.join_experiment(exp.experiment_id, p2.participant_id)
    rnd = eng.start_round(exp.experiment_id)
    update = eng.submit_update(rnd.round_id, p1.participant_id, [1.0, 2.0, 3.0], num_samples=50)
    assert update is not None
    assert update.participant_id == p1.participant_id


def test_aggregate_round():
    eng = FederatedCoordinator()
    p1 = eng.register_participant("u1", "A")
    p2 = eng.register_participant("u2", "B")
    exp = eng.create_experiment("Test")
    eng.join_experiment(exp.experiment_id, p1.participant_id)
    eng.join_experiment(exp.experiment_id, p2.participant_id)
    rnd = eng.start_round(exp.experiment_id)
    eng.submit_update(rnd.round_id, p1.participant_id, [1.0, 2.0], num_samples=50)
    eng.submit_update(rnd.round_id, p2.participant_id, [3.0, 4.0], num_samples=50)
    result = eng.aggregate_round(rnd.round_id)
    assert result is not None
    assert result.status == "completed"
    assert len(result.aggregated_weights) == 2


def test_aggregate_empty_round():
    eng = FederatedCoordinator()
    p1 = eng.register_participant("u1", "A")
    p2 = eng.register_participant("u2", "B")
    exp = eng.create_experiment("Test")
    eng.join_experiment(exp.experiment_id, p1.participant_id)
    eng.join_experiment(exp.experiment_id, p2.participant_id)
    rnd = eng.start_round(exp.experiment_id)
    assert eng.aggregate_round(rnd.round_id) is None


def test_privacy_report():
    eng = FederatedCoordinator()
    p1 = eng.register_participant("u1", "A")
    p2 = eng.register_participant("u2", "B")
    exp = eng.create_experiment("Test", epsilon_total=10.0)
    eng.join_experiment(exp.experiment_id, p1.participant_id)
    eng.join_experiment(exp.experiment_id, p2.participant_id)
    rnd = eng.start_round(exp.experiment_id)
    eng.submit_update(rnd.round_id, p1.participant_id, [1.0], num_samples=10)
    eng.submit_update(rnd.round_id, p2.participant_id, [2.0], num_samples=10)
    eng.aggregate_round(rnd.round_id)
    report = eng.privacy_report(exp.experiment_id)
    assert report is not None
    assert report["epsilon_total"] == 10.0
    # Per-round accounting: exactly one epsilon_per_round unit, not the
    # whole remaining budget.
    assert report["epsilon_spent"] == report["epsilon_per_round"] == 1.0
    assert report["epsilon_remaining"] == 9.0
    assert report["rounds_completed"] == 1


def test_training_history():
    eng = FederatedCoordinator()
    p1 = eng.register_participant("u1", "A")
    p2 = eng.register_participant("u2", "B")
    exp = eng.create_experiment("Test")
    eng.join_experiment(exp.experiment_id, p1.participant_id)
    eng.join_experiment(exp.experiment_id, p2.participant_id)
    rnd = eng.start_round(exp.experiment_id)
    eng.submit_update(rnd.round_id, p1.participant_id, [1.0])
    eng.submit_update(rnd.round_id, p2.participant_id, [2.0])
    eng.aggregate_round(rnd.round_id)
    history = eng.training_history(exp.experiment_id)
    assert len(history) == 1


def test_compute_private_statistic():
    # Seeded coordinator → the Laplace release is exactly reconstructible:
    # values clamped to [0, 1], mean 0.4, sensitivity (1 − 0)/3, b = Δ/ε.
    eng = FederatedCoordinator(rng=random.Random(7))
    result = eng.compute_private_statistic([0.2, 0.4, 0.6], epsilon=1.0, mechanism="laplace")
    expected = 0.4 + dp.sample_laplace(dp.laplace_scale(1.0, 1.0 / 3.0), random.Random(7))
    assert result["n"] == 3
    assert result["noised_mean"] == round(expected, 6)
    assert result["sensitivity"] == 1.0 / 3.0
    assert result["mechanism"] == "laplace"
    assert "mean" not in result  # the raw mean is never released


def test_compute_private_statistic_empty():
    eng = FederatedCoordinator()
    result = eng.compute_private_statistic([])
    assert result["n"] == 0
    assert result["noised_mean"] == 0.0


def test_dp_budget_exhaustion():
    eng = FederatedCoordinator()
    p1 = eng.register_participant("u1", "A")
    p2 = eng.register_participant("u2", "B")
    # Budget below one per-round unit — the first round spends what remains
    # and exhausts the experiment.
    exp = eng.create_experiment("Test", epsilon_total=0.01)
    eng.join_experiment(exp.experiment_id, p1.participant_id)
    eng.join_experiment(exp.experiment_id, p2.participant_id)
    rnd = eng.start_round(exp.experiment_id)
    eng.submit_update(rnd.round_id, p1.participant_id, [1.0])
    eng.submit_update(rnd.round_id, p2.participant_id, [2.0])
    eng.aggregate_round(rnd.round_id)
    report = eng.privacy_report(exp.experiment_id)
    assert report["exhausted"] is True
    # Can't start another round
    assert eng.start_round(exp.experiment_id) is None


def test_weighted_avg_aggregation():
    eng = FederatedCoordinator()
    p1 = eng.register_participant("u1", "A")
    p2 = eng.register_participant("u2", "B")
    exp = eng.create_experiment("Test", aggregation="weighted_avg")
    eng.join_experiment(exp.experiment_id, p1.participant_id)
    eng.join_experiment(exp.experiment_id, p2.participant_id)
    rnd = eng.start_round(exp.experiment_id)
    eng.submit_update(rnd.round_id, p1.participant_id, [2.0], num_samples=100)
    eng.submit_update(rnd.round_id, p2.participant_id, [4.0], num_samples=100)
    result = eng.aggregate_round(rnd.round_id)
    assert result is not None
    assert result.status == "completed"
