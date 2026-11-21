# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Differential-privacy primitives tests
"""Tests for :mod:`fluctara.dp`.

The analytic Gaussian calibration is verified against its own defining
inequality (Balle & Wang 2018, Theorem 8) evaluated through
``fluctara.stats.normal_cdf`` — a check that holds for whichever backend
(Rust or floor) is loaded — plus the classical-bound ordering, monotonicity
and Δ-scaling. Noise sampling is exercised with injected ``random.Random``
generators, so every stochastic assertion is either deterministic or a
5σ-tolerance moment check.
"""

from __future__ import annotations

import importlib
import math
import random
import sys

import pytest

from fluctara import dp, stats

#: The implementations this process can run: the Python floor always, and the
#: compiled engine when it is installed, as on CI's coverage shards.
IMPLEMENTATIONS = ["python", *(["native"] if dp._HAS_RUST else [])]


@pytest.fixture(autouse=True, params=IMPLEMENTATIONS)
def implementation(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> str:
    """Run every test against each implementation of the clipping and calibration kernels."""
    if request.param == "python":
        monkeypatch.setattr(dp, "_HAS_RUST", False)
    return str(request.param)


def _privacy_profile(sigma: float, epsilon: float, sensitivity: float) -> float:
    """Balle & Wang (2018, Theorem 8) privacy profile of the Gaussian mechanism."""
    a = sensitivity / (2.0 * sigma) - epsilon * sigma / sensitivity
    b = -sensitivity / (2.0 * sigma) - epsilon * sigma / sensitivity
    return stats.normal_cdf(a) - math.exp(epsilon) * stats.normal_cdf(b)


class TestClipping:
    def test_l1_within_bound_is_identity(self) -> None:
        assert dp.clip_l1([0.5, -0.25], 1.0) == [0.5, -0.25]

    def test_l1_projects_onto_the_ball(self) -> None:
        clipped = dp.clip_l1([3.0, -1.0], 1.0)
        assert sum(abs(x) for x in clipped) == pytest.approx(1.0, abs=1e-12)
        assert clipped == pytest.approx([0.75, -0.25])

    def test_l2_within_bound_is_identity(self) -> None:
        assert dp.clip_l2([0.6, 0.8], 1.0) == [0.6, 0.8]

    def test_l2_projects_onto_the_ball(self) -> None:
        clipped = dp.clip_l2([3.0, 4.0], 1.0)
        assert math.sqrt(sum(x * x for x in clipped)) == pytest.approx(1.0, abs=1e-12)
        assert clipped == pytest.approx([0.6, 0.8])

    def test_non_finite_coordinates_are_zeroed(self) -> None:
        assert dp.clip_l1([math.nan, math.inf, 0.5], 1.0) == [0.0, 0.0, 0.5]

    def test_degenerate_bound_yields_the_zero_vector(self) -> None:
        assert dp.clip_l2([1.0, 2.0], 0.0) == [0.0, 0.0]
        assert dp.clip_l1([1.0], math.nan) == [0.0]


class TestLaplaceScale:
    def test_scale_is_sensitivity_over_epsilon(self) -> None:
        assert dp.laplace_scale(2.0, 1.5) == pytest.approx(0.75)

    def test_domain_guards(self) -> None:
        with pytest.raises(ValueError, match="epsilon"):
            dp.laplace_scale(0.0, 1.0)
        with pytest.raises(ValueError, match="epsilon"):
            dp.laplace_scale(math.inf, 1.0)
        with pytest.raises(ValueError, match="sensitivity"):
            dp.laplace_scale(1.0, 0.0)


class TestSampleLaplace:
    def test_default_sampling_leaves_the_module_prng_untouched(self) -> None:
        state = random.getstate()
        try:
            random.seed(872104)
            before = random.getstate()
            values = [dp.sample_laplace(1.0) for _ in range(16)]
            assert all(math.isfinite(value) for value in values)
            assert random.getstate() == before
        finally:
            random.setstate(state)

    def test_seeded_sampling_is_deterministic(self) -> None:
        a = dp.sample_laplace(2.0, random.Random(42))
        b = dp.sample_laplace(2.0, random.Random(42))
        assert a == b

    def test_moments_match_the_distribution(self) -> None:
        rng = random.Random(7)
        scale = 2.0
        n = 100_000
        samples = [dp.sample_laplace(scale, rng) for _ in range(n)]
        # Var = 2b² → SE(mean) = b·√(2/n); E|X| = b with SE ≈ b/√n.
        assert abs(sum(samples) / n) < 5.0 * scale * math.sqrt(2.0 / n)
        mean_abs = sum(abs(x) for x in samples) / n
        assert abs(mean_abs - scale) < 5.0 * scale / math.sqrt(n)

    def test_u_zero_endpoint_is_clamped_to_finite(self) -> None:
        class _ZeroUniform(random.Random):
            def random(self) -> float:
                return 0.0

        x = dp.sample_laplace(1.0, _ZeroUniform())
        assert math.isfinite(x)
        assert x < 0.0

    def test_scale_guard(self) -> None:
        with pytest.raises(ValueError, match="scale"):
            dp.sample_laplace(0.0)


def test_default_gaussian_release_leaves_the_module_prng_untouched() -> None:
    state = random.getstate()
    try:
        random.seed(872104)
        before = random.getstate()
        values = dp.add_gaussian_noise([0.0] * 16, 1.0)
        assert len(values) == 16
        assert all(math.isfinite(value) for value in values)
        assert random.getstate() == before
    finally:
        random.setstate(state)


class TestAnalyticGaussianSigma:
    def test_satisfies_the_defining_inequality_minimally(self) -> None:
        for eps, delta in [(0.5, 1e-5), (1.0, 1e-6), (10.0, 1e-6), (0.1, 1e-3)]:
            sigma = dp.analytic_gaussian_sigma(eps, delta, 1.0)
            assert _privacy_profile(sigma, eps, 1.0) <= delta
            # 1% less noise must violate the (ε, δ) inequality.
            assert _privacy_profile(0.99 * sigma, eps, 1.0) > delta

    def test_beats_the_classical_bound_where_it_applies(self) -> None:
        # Classical σ = Δ·√(2·ln(1.25/δ))/ε is valid only for ε < 1 and is
        # never tighter than the analytic calibration.
        eps, delta = 0.5, 1e-5
        classical = math.sqrt(2.0 * math.log(1.25 / delta)) / eps
        assert dp.analytic_gaussian_sigma(eps, delta, 1.0) < classical

    def test_valid_beyond_epsilon_one_where_the_classical_formula_is_not(self) -> None:
        sigma = dp.analytic_gaussian_sigma(10.0, 1e-6, 1.0)
        assert sigma > 0.0
        assert _privacy_profile(sigma, 10.0, 1.0) <= 1e-6

    def test_monotone_in_epsilon_and_delta_and_linear_in_sensitivity(self) -> None:
        s1 = dp.analytic_gaussian_sigma(1.0, 1e-5, 1.0)
        assert dp.analytic_gaussian_sigma(2.0, 1e-5, 1.0) < s1
        assert dp.analytic_gaussian_sigma(1.0, 1e-6, 1.0) > s1
        assert dp.analytic_gaussian_sigma(1.0, 1e-5, 2.0) == pytest.approx(2.0 * s1, rel=1e-6)

    def test_domain_guards(self) -> None:
        bad_parameters = [
            (0.0, 1e-5, 1.0),
            (501.0, 1e-5, 1.0),
            (1.0, 0.0, 1.0),
            (1.0, 1.0, 1.0),
            (1.0, 1e-5, 0.0),
            (1.0, 1e-5, math.inf),
        ]
        for bad in bad_parameters:
            with pytest.raises(ValueError):
                dp.analytic_gaussian_sigma(*bad)


class TestNoiseApplication:
    def test_laplace_noise_is_seed_reproducible_per_coordinate(self) -> None:
        values = [1.0, -2.0, 3.0]
        noised = dp.add_laplace_noise(values, 0.5, random.Random(9))
        rng = random.Random(9)
        expected = [v + dp.sample_laplace(0.5, rng) for v in values]
        assert noised == expected

    def test_gaussian_noise_is_seed_reproducible_per_coordinate(self) -> None:
        values = [0.0, 1.0]
        noised = dp.add_gaussian_noise(values, 0.3, random.Random(11))
        rng = random.Random(11)
        expected = [v + rng.gauss(0.0, 0.3) for v in values]
        assert noised == expected

    def test_gaussian_sigma_guard(self) -> None:
        with pytest.raises(ValueError, match="sigma"):
            dp.add_gaussian_noise([1.0], 0.0)


def test_the_floor_refuses_when_bracketing_exceeds_its_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The floor stops doubling its upper bracket after the iteration budget instead of looping."""
    monkeypatch.setattr(dp, "_HAS_RUST", False)
    monkeypatch.setattr(dp, "_CALIBRATION_MAX_ITER", 0)
    with pytest.raises(ValueError, match="bracketing failed"):
        dp.analytic_gaussian_sigma(0.01, 1e-10, 1.0)


def test_a_bisection_stopped_early_returns_the_private_upper_bracket(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Stopped before converging, the floor returns its upper bracket, which is still private."""
    monkeypatch.setattr(dp, "_HAS_RUST", False)
    monkeypatch.setattr(dp, "_CALIBRATION_MAX_ITER", 3)
    early = dp.analytic_gaussian_sigma(1.0, 1e-5, 1.0)
    assert _privacy_profile(early, 1.0, 1.0) <= 1e-5
    monkeypatch.setattr(dp, "_CALIBRATION_MAX_ITER", 200)
    assert early >= dp.analytic_gaussian_sigma(1.0, 1e-5, 1.0)


def test_without_the_engine_the_module_selects_the_python_floor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An absent engine is detected at import and the module falls back to Python."""
    with monkeypatch.context() as isolated:
        isolated.setitem(sys.modules, "fluctara_engine", None)
        assert importlib.reload(dp)._HAS_RUST is False
    assert importlib.reload(dp)._HAS_RUST is ("native" in IMPLEMENTATIONS)


if "native" in IMPLEMENTATIONS:

    def test_the_python_floor_and_the_engine_agree(monkeypatch: pytest.MonkeyPatch) -> None:
        """Both implementations clip and calibrate the same inputs to the same results."""
        vectors = [[3.0, -4.0], [0.1, 0.2], [math.inf, 1.0, math.nan, -2.0], []]
        bounds = [1.0, 5.0, 0.0, -1.0, math.inf, math.nan]
        calibrations = [
            (epsilon, delta, sensitivity)
            for epsilon in (0.1, 0.5, 1.0, 3.0, 10.0)
            for delta in (1e-5, 1e-3)
            for sensitivity in (1.0, 2.5)
        ]
        refusals = [(0.0, 1e-5, 1.0), (1.0, 0.0, 1.0), (1.0, 1e-5, 0.0), (math.nan, 1e-5, 1.0)]

        def run() -> tuple[list[list[float]], list[float], list[str]]:
            clipped = [
                clip(vector, bound)
                for clip in (dp.clip_l1, dp.clip_l2)
                for vector in vectors
                for bound in bounds
            ]
            sigmas = [dp.analytic_gaussian_sigma(*case) for case in calibrations]
            messages = []
            for case in refusals:
                with pytest.raises(ValueError) as refused:
                    dp.analytic_gaussian_sigma(*case)
                messages.append(str(refused.value))
            return clipped, sigmas, messages

        monkeypatch.setattr(dp, "_HAS_RUST", True)
        native = run()
        monkeypatch.setattr(dp, "_HAS_RUST", False)
        floor = run()
        assert [len(vector) for vector in floor[0]] == [len(vector) for vector in native[0]]
        flat_floor = [value for vector in floor[0] for value in vector]
        flat_native = [value for vector in native[0] for value in vector]
        assert flat_floor == pytest.approx(flat_native, rel=1e-12, abs=1e-15)
        assert floor[1] == pytest.approx(native[1], rel=1e-9)
        # Both refuse the same inputs. The texts differ: the floor names the parameter,
        # the engine's binding reports the three together ("epsilon/delta/sensitivity").
        for message in (*floor[2], *native[2]):
            assert message.startswith("analytic_gaussian_sigma: ")
            assert message.endswith("out of domain")
        assert len(floor[2]) == len(native[2]) == len(refusals)
