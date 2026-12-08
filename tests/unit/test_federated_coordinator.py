# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Federated Coordinator

from __future__ import annotations

import random
import time
from typing import Any

import pytest

from fluctara import dp
from fluctara.federated.coordinator import FederatedCoordinator, FLExperiment
from tests.unit._optional import must
from tests.unit._perf_budget import perf_budget


def test_create_experiment() -> None:
    """A created experiment retains the requested name/quorum through public registry reads."""
    eng = FederatedCoordinator()
    exp = eng.create_experiment("Test FL", min_participants=3)
    stored = eng.get_experiment(exp.experiment_id)
    assert stored is not None
    assert stored["experiment_id"] == exp.experiment_id
    assert stored["name"] == "Test FL"
    assert stored["min_participants"] == 3
    assert eng.list_experiments() == [stored]


def test_register_participant() -> None:
    """Registration preserves the active participant's owner and display name in the registry."""
    eng = FederatedCoordinator()
    p = eng.register_participant("org1", "Hospital A")
    stored = eng.get_participant(p.participant_id)
    assert stored is not None
    assert stored["participant_id"] == p.participant_id
    assert stored["user_id"] == "org1"
    assert stored["display_name"] == "Hospital A"
    assert stored["status"] == "active"
    assert eng.list_participants(status="active") == [stored]


def test_list_experiments() -> None:
    eng = FederatedCoordinator()
    eng.create_experiment("A")
    eng.create_experiment("B")
    assert len(eng.list_experiments()) == 2


class TestFederatedCoordinator:
    """Participant lifecycle, aggregation strategies and differential privacy."""

    def test_revoke_participant(self) -> None:
        eng = FederatedCoordinator()
        p = eng.register_participant("u1", "Alice", 100)
        assert eng.revoke_participant(p.participant_id) is True

    def test_join_experiment_revoked(self) -> None:
        eng = FederatedCoordinator()
        p = eng.register_participant("u1", "Alice", 100)
        eng.revoke_participant(p.participant_id)
        exp = eng.create_experiment("test")
        assert eng.join_experiment(exp.experiment_id, p.participant_id) is False

    def test_start_round_not_enough_participants(self) -> None:
        eng = FederatedCoordinator()
        exp = eng.create_experiment("test", min_participants=3)
        p = eng.register_participant("u1", "Alice")
        eng.join_experiment(exp.experiment_id, p.participant_id)
        assert eng.start_round(exp.experiment_id) is None

    def test_aggregate_weighted_avg(self) -> None:
        """Weighted metadata releases a private uniform mean independent of sample counts."""
        eng = FederatedCoordinator(rng=random.Random(7))
        exp = eng.create_experiment("test", aggregation="weighted_avg", privacy_mechanism="laplace")
        p1 = eng.register_participant("u1", "Alice", 100)
        p2 = eng.register_participant("u2", "Bob", 200)
        eng.join_experiment(exp.experiment_id, p1.participant_id)
        eng.join_experiment(exp.experiment_id, p2.participant_id)
        rnd = eng.start_round(exp.experiment_id)
        eng.submit_update(must(rnd).round_id, p1.participant_id, [0.1, 0.2], 100)
        eng.submit_update(must(rnd).round_id, p2.participant_id, [0.5, 0.4], 200)
        released = eng.aggregate_round(must(rnd).round_id)
        assert released is not None
        expected = dp.add_laplace_noise([0.3, 0.3], dp.laplace_scale(1.0, 1.0), random.Random(7))
        assert released.aggregated_weights == pytest.approx(expected)
        assert released.status == "completed"
        assert released.epsilon_spent == 1.0
        assert exp.dp_budget.epsilon_spent == 1.0
        assert exp.rounds_completed == 1
        assert must(eng.get_round(released.round_id))["aggregated_weights"] == pytest.approx(
            expected
        )

    def test_aggregate_fed_prox(self) -> None:
        """FedProx metadata preserves the same public private-uniform-mean release contract."""
        eng = FederatedCoordinator(rng=random.Random(7))
        exp = eng.create_experiment("test", aggregation="fed_prox", privacy_mechanism="laplace")
        p1 = eng.register_participant("u1", "Alice")
        p2 = eng.register_participant("u2", "Bob")
        eng.join_experiment(exp.experiment_id, p1.participant_id)
        eng.join_experiment(exp.experiment_id, p2.participant_id)
        rnd = eng.start_round(exp.experiment_id)
        eng.submit_update(must(rnd).round_id, p1.participant_id, [0.2])
        eng.submit_update(must(rnd).round_id, p2.participant_id, [0.8])
        released = eng.aggregate_round(must(rnd).round_id)
        assert released is not None
        expected = dp.add_laplace_noise([0.5], dp.laplace_scale(1.0, 1.0), random.Random(7))
        assert released.aggregated_weights == pytest.approx(expected)
        assert released.status == "completed"
        assert released.epsilon_spent == 1.0
        assert exp.dp_budget.epsilon_spent == 1.0
        assert exp.rounds_completed == 1
        assert must(eng.get_round(released.round_id))["aggregated_weights"] == pytest.approx(
            expected
        )

    def test_privacy_report(self) -> None:
        eng = FederatedCoordinator()
        exp = eng.create_experiment("test")
        result = eng.privacy_report(exp.experiment_id)
        assert result is not None
        assert result["exhausted"] is False

    def test_laplace_noise(self) -> None:
        eng = FederatedCoordinator()
        result = eng.compute_private_statistic([1.0, 2.0, 3.0], mechanism="laplace")
        assert result["n"] == 3

    def test_training_history(self) -> None:
        eng = FederatedCoordinator()
        exp = eng.create_experiment("test")
        p1 = eng.register_participant("u1", "A")
        p2 = eng.register_participant("u2", "B")
        eng.join_experiment(exp.experiment_id, p1.participant_id)
        eng.join_experiment(exp.experiment_id, p2.participant_id)
        rnd = eng.start_round(exp.experiment_id)
        eng.submit_update(must(rnd).round_id, p1.participant_id, [1.0])
        eng.submit_update(must(rnd).round_id, p2.participant_id, [2.0])
        eng.aggregate_round(must(rnd).round_id)
        assert len(eng.training_history(exp.experiment_id)) == 1

    def test_list_participants_with_status(self) -> None:
        eng = FederatedCoordinator()
        eng.register_participant("u1", "A")
        assert len(eng.list_participants(status="active")) == 1


class TestFederatedEdgeCases:
    """Not-found returns, idempotent join, the no-privacy noise path and defensive guards."""

    def _ready_round(self, aggregation: str = "fed_avg") -> Any:
        eng = FederatedCoordinator()
        exp = eng.create_experiment("e", aggregation=aggregation)
        p1 = eng.register_participant("u1", "A")
        p2 = eng.register_participant("u2", "B")
        eng.join_experiment(exp.experiment_id, p1.participant_id)
        eng.join_experiment(exp.experiment_id, p2.participant_id)
        rnd = eng.start_round(exp.experiment_id)
        return eng, exp, (p1, p2), rnd

    def test_zero_epsilon_is_rejected_not_noiseless(self) -> None:
        # ε = 0 used to return the exact mean under a "private" API — a full
        # disclosure. A DP release with no budget must refuse, not leak.
        eng = FederatedCoordinator()
        with pytest.raises(ValueError, match="epsilon"):
            eng.compute_private_statistic([2.0, 4.0], epsilon=0.0)

    def test_revoke_unknown_participant(self) -> None:
        assert FederatedCoordinator().revoke_participant("ghost") is False

    def test_join_is_idempotent(self) -> None:
        eng = FederatedCoordinator()
        exp = eng.create_experiment("e")
        p = eng.register_participant("u1", "A")
        eng.join_experiment(exp.experiment_id, p.participant_id)
        eng.join_experiment(exp.experiment_id, p.participant_id)
        assert (
            must(eng.get_experiment(exp.experiment_id))["participant_ids"].count(p.participant_id)
            == 1
        )

    def test_start_round_unknown_experiment(self) -> None:
        assert FederatedCoordinator().start_round("ghost") is None

    def test_submit_update_unknown_round(self) -> None:
        assert FederatedCoordinator().submit_update("ghost", "p", [1.0]) is None

    def test_submit_update_participant_not_in_round(self) -> None:
        eng, _exp, _ps, rnd = self._ready_round()
        outsider = eng.register_participant("u9", "Z")
        assert eng.submit_update(rnd.round_id, outsider.participant_id, [1.0]) is None

    def test_submit_update_from_an_unregistered_roster_id_is_refused(self) -> None:
        # A roster id with no registry entry is not an active participant.
        """An update from an unregistered roster id is refused."""
        eng, _exp, _ps, rnd = self._ready_round()
        rnd.participant_ids.append("orphan")
        assert eng.submit_update(rnd.round_id, "orphan", [1.0]) is None

    def test_aggregate_round_orphaned_experiment(self) -> None:
        eng, exp, ps, rnd = self._ready_round()
        eng.submit_update(rnd.round_id, ps[0].participant_id, [1.0])
        del eng._experiments[exp.experiment_id]
        assert eng.aggregate_round(rnd.round_id) is None

    def test_aggregate_empty_updates(self) -> None:
        assert FederatedCoordinator._clipped_uniform_mean([], 1.0, "laplace") == []

    def test_get_round_found_and_missing(self) -> None:
        eng, _exp, _ps, rnd = self._ready_round()
        assert eng.get_round(rnd.round_id) is not None
        assert eng.get_round("ghost") is None

    def test_training_history_unknown_experiment(self) -> None:
        assert FederatedCoordinator().training_history("ghost") == []

    def test_privacy_report_unknown_experiment(self) -> None:
        assert FederatedCoordinator().privacy_report("ghost") is None

    def test_get_participant_found_and_missing(self) -> None:
        eng = FederatedCoordinator()
        p = eng.register_participant("u1", "A")
        assert eng.get_participant(p.participant_id) is not None
        assert eng.get_participant("ghost") is None

    def test_list_participants_no_filter(self) -> None:
        eng = FederatedCoordinator()
        eng.register_participant("u1", "A")
        eng.register_participant("u2", "B")
        assert len(eng.list_participants()) == 2

    def test_start_round_exhausted_budget(self) -> None:
        eng = FederatedCoordinator()
        exp = eng.create_experiment("e", epsilon_total=1.0, epsilon_per_round=1.0)
        p1 = eng.register_participant("u1", "A")
        p2 = eng.register_participant("u2", "B")
        eng.join_experiment(exp.experiment_id, p1.participant_id)
        eng.join_experiment(exp.experiment_id, p2.participant_id)
        rnd = must(eng.start_round(exp.experiment_id))
        overlapping = must(eng.start_round(exp.experiment_id))
        for target_round in (rnd, overlapping):
            eng.submit_update(target_round.round_id, p1.participant_id, [1.0])
            eng.submit_update(target_round.round_id, p2.participant_id, [1.0])
        assert eng.aggregate_round(rnd.round_id) is not None  # spends the single per-round unit
        assert exp.dp_budget.exhausted
        assert eng.aggregate_round(overlapping.round_id) is None
        assert exp.dp_budget.epsilon_spent == 1.0
        assert eng.start_round(exp.experiment_id) is None

    def test_budget_supports_multiple_rounds(self) -> None:
        # Regression: the engine used to spend the ENTIRE remaining budget in
        # the first aggregation, so no experiment could ever run round two.
        eng = FederatedCoordinator()
        exp = eng.create_experiment("e", epsilon_total=10.0, epsilon_per_round=1.0)
        p1 = eng.register_participant("u1", "A")
        p2 = eng.register_participant("u2", "B")
        eng.join_experiment(exp.experiment_id, p1.participant_id)
        eng.join_experiment(exp.experiment_id, p2.participant_id)
        for expected_spend in (1.0, 2.0, 3.0):
            rnd = eng.start_round(exp.experiment_id)
            assert rnd is not None
            eng.submit_update(rnd.round_id, p1.participant_id, [0.5])
            eng.submit_update(rnd.round_id, p2.participant_id, [0.25])
            assert eng.aggregate_round(rnd.round_id) is not None
            assert exp.dp_budget.epsilon_spent == expected_spend
        assert not exp.dp_budget.exhausted
        assert exp.rounds_completed == 3

    def test_final_round_spends_only_the_remaining_budget(self) -> None:
        eng = FederatedCoordinator()
        exp = eng.create_experiment("e", epsilon_total=1.5, epsilon_per_round=1.0)
        p1 = eng.register_participant("u1", "A")
        p2 = eng.register_participant("u2", "B")
        eng.join_experiment(exp.experiment_id, p1.participant_id)
        eng.join_experiment(exp.experiment_id, p2.participant_id)
        for _ in range(2):
            rnd = eng.start_round(exp.experiment_id)
            eng.submit_update(must(rnd).round_id, p1.participant_id, [0.5])
            eng.submit_update(must(rnd).round_id, p2.participant_id, [0.5])
            eng.aggregate_round(must(rnd).round_id)
        # Second round had only 0.5 left — it must spend exactly that, not
        # overdraw to the nominal per-round unit.
        assert exp.dp_budget.epsilon_spent == 1.5
        assert exp.dp_budget.exhausted

    def test_create_experiment_validates_the_privacy_contract(self) -> None:
        eng = FederatedCoordinator()
        with pytest.raises(ValueError, match="privacy_mechanism"):
            eng.create_experiment("e", privacy_mechanism="exponential")
        with pytest.raises(ValueError, match="epsilon_total"):
            eng.create_experiment("e", epsilon_total=0.0)
        with pytest.raises(ValueError, match="epsilon_per_round"):
            eng.create_experiment("e", epsilon_per_round=-1.0)
        with pytest.raises(ValueError, match="delta"):
            eng.create_experiment("e", delta=1.0)
        with pytest.raises(ValueError, match="clip_norm"):
            eng.create_experiment("e", clip_norm=0.0)

    def test_aggregate_round_without_updates(self) -> None:
        eng, _exp, _ps, rnd = self._ready_round()
        assert eng.aggregate_round(rnd.round_id) is None

    def test_private_statistic_empty_values(self) -> None:
        result = FederatedCoordinator().compute_private_statistic([])
        assert result["n"] == 0
        assert result["noised_mean"] == 0.0
        assert "mean" not in result  # the raw mean is never released


class TestFederatedPerformance:
    """Submit and aggregation sit on the federated-learning hot path.

    One round with many updates measures the clip-and-average release cost;
    the DP budget (per-round accounting) is irrelevant at this scale.
    """

    def test_submit_and_aggregate_budget(self) -> None:
        eng = FederatedCoordinator()
        exp = eng.create_experiment("perf", epsilon_total=1e9)
        p1 = eng.register_participant("u1", "A", 100)
        p2 = eng.register_participant("u2", "B", 100)
        eng.join_experiment(exp.experiment_id, p1.participant_id)
        eng.join_experiment(exp.experiment_id, p2.participant_id)
        rnd = eng.start_round(exp.experiment_id)
        start = time.perf_counter()
        for _ in range(5_000):
            eng.submit_update(must(rnd).round_id, p1.participant_id, [1.0, 2.0, 3.0], 100)
            eng.submit_update(must(rnd).round_id, p2.participant_id, [4.0, 5.0, 6.0], 100)
        eng.aggregate_round(must(rnd).round_id)
        elapsed = time.perf_counter() - start
        assert elapsed < perf_budget(6.0), f"federated submit+aggregate too slow: {elapsed:.3f}s"


class TestRevocationAndQuorum:
    """Revoked participants stop counting, and no round releases below its quorum."""

    @staticmethod
    def _round_of_three() -> tuple[FederatedCoordinator, FLExperiment, list[str], str]:
        eng = FederatedCoordinator(rng=random.Random(7))
        exp = eng.create_experiment("e", min_participants=2)
        ids = [eng.register_participant(f"u{i}", f"P{i}").participant_id for i in range(3)]
        for pid in ids:
            eng.join_experiment(exp.experiment_id, pid)
        rnd = must(eng.start_round(exp.experiment_id))
        return eng, exp, ids, rnd.round_id

    def test_a_revoked_participant_cannot_submit(self) -> None:
        """A revoked participant cannot submit."""
        eng, _exp, ids, rid = self._round_of_three()
        eng.revoke_participant(ids[0])
        assert eng.submit_update(rid, ids[0], [1.0]) is None

    def test_one_update_per_participant_per_round(self) -> None:
        """One update per participant per round."""
        eng, _exp, ids, rid = self._round_of_three()
        assert eng.submit_update(rid, ids[0], [1.0]) is not None
        assert eng.submit_update(rid, ids[0], [1.0]) is None

    def test_a_round_below_quorum_is_not_released(self) -> None:
        """A round below quorum is not released."""
        eng, exp, ids, rid = self._round_of_three()
        eng.submit_update(rid, ids[0], [1.0])
        assert eng.aggregate_round(rid) is None
        assert exp.dp_budget.epsilon_spent == 0.0

    def test_updates_of_participants_revoked_after_submitting_are_left_out(self) -> None:
        """Updates of participants revoked after submitting are left out."""
        eng, exp, ids, rid = self._round_of_three()
        for pid in ids[:2]:
            eng.submit_update(rid, pid, [1.0])
        eng.revoke_participant(ids[1])
        assert eng.aggregate_round(rid) is None  # one active update left, quorum is two
        eng.submit_update(rid, ids[2], [1.0])
        released = must(eng.aggregate_round(rid))
        assert released.status == "completed"
        assert exp.dp_budget.delta_spent == exp.dp_budget.delta
        assert must(eng.privacy_report(exp.experiment_id))["delta_spent"] == exp.dp_budget.delta

    def test_a_round_needs_enough_active_members_to_start(self) -> None:
        """A round needs enough active members to start."""
        eng = FederatedCoordinator()
        exp = eng.create_experiment("e", min_participants=2)
        ids = [eng.register_participant(f"u{i}", f"P{i}").participant_id for i in range(2)]
        for pid in ids:
            eng.join_experiment(exp.experiment_id, pid)
        eng.revoke_participant(ids[0])
        assert eng.start_round(exp.experiment_id) is None

    def test_a_completed_round_is_not_released_twice(self) -> None:
        """A completed round is not released twice."""
        eng, exp, ids, rid = self._round_of_three()
        for pid in ids[:2]:
            eng.submit_update(rid, pid, [1.0])
        assert eng.aggregate_round(rid) is not None
        assert eng.aggregate_round(rid) is None
        assert exp.dp_budget.epsilon_spent == exp.dp_budget.epsilon_per_round
