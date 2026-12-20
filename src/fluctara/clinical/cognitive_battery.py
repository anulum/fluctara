# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cognitive Battery
"""GENUS cognitive assessment battery.

GENUS cognitive battery: face-name, digit span, trail making, verbal fluency, stroop,
n-back, clock drawing, ADAS-Cog composite, CDR-SB.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum

from fluctara import stats


class TestType(StrEnum):
    """Identify the assessment used to select a user's baseline.

    Forward and backward digit spans have separate histories, as do trail
    making tasks A and B. All n-back levels share the same test type.
    """

    FACE_NAME = "face_name"
    DIGIT_SPAN_FORWARD = "digit_span_forward"
    DIGIT_SPAN_BACKWARD = "digit_span_backward"
    TRAIL_MAKING_A = "trail_making_a"
    TRAIL_MAKING_B = "trail_making_b"
    VERBAL_FLUENCY = "verbal_fluency"
    STROOP = "stroop"
    N_BACK = "n_back"
    CLOCK_DRAWING = "clock_drawing"
    ADAS_COG = "adas_cog"
    CDR_SB = "cdr_sb"


# Normative data
_TRAIL_A_MEAN_S = 29.0
_TRAIL_A_SD = 10.0
_TRAIL_B_MEAN_S = 75.0
_TRAIL_B_SD = 25.0
_DIGIT_MAX_SPAN = 9
_FACE_NAME_PAIRS = 8


@dataclass
class TestResult:
    """Store one scored assessment and its comparison with the first result.

    The battery records the raw score in task units and the normalised score
    to one decimal place. The first result has no baseline. A zero baseline
    is retained, but leaves the percentage change undefined. The timestamp
    is an ISO 8601 string in UTC.
    """

    result_id: str
    user_id: str
    test_type: TestType
    raw_score: float
    normalized_score: float
    baseline_score: float | None = None
    change_pct: float | None = None
    interpretation: str = ""
    timestamp: str = ""


@dataclass
class CognitiveBattery:
    """Administers and scores cognitive assessments."""

    _results: dict[str, list[TestResult]] = field(default_factory=dict)

    def score_face_name(
        self, user_id: str, correct: int, total: int = _FACE_NAME_PAIRS
    ) -> TestResult:
        """Record the fraction of face and name pairs recalled correctly.

        Parameters
        ----------
        user_id : str
            Account whose assessment history receives the result.
        correct : int
            Number of correctly recalled pairs.
        total : int
            Pairs presented, eight by default. The divisor is at least one.
            Optional.

        Returns
        -------
        TestResult
            The raw fraction and its percentage on the normalised scale.
        """
        raw = correct / max(total, 1)
        normalized = raw * 100.0
        interp = (
            "excellent" if normalized >= 87.5 else "good" if normalized >= 62.5 else "below average"
        )
        return self._record(user_id, TestType.FACE_NAME, raw, normalized, interp)

    def score_digit_span(
        self, user_id: str, max_span: int, direction: str = "forward"
    ) -> TestResult:
        """Record the longest digit sequence repeated in the requested order.

        Parameters
        ----------
        user_id : str
            Account whose assessment history receives the result.
        max_span : int
            Length of the longest correctly repeated sequence.
        direction : str
            The default ``"forward"`` selects the forward baseline and thresholds.
            All other values select the backward task.
            Optional.

        Returns
        -------
        TestResult
            The span in digits and its percentage of the nine-digit reference.
        """
        test_type = (
            TestType.DIGIT_SPAN_FORWARD if direction == "forward" else TestType.DIGIT_SPAN_BACKWARD
        )
        raw = float(max_span)
        normalized = (max_span / _DIGIT_MAX_SPAN) * 100.0
        if direction == "forward":
            interp = (
                "excellent"
                if max_span >= 7
                else "good"
                if max_span >= 6
                else "average"
                if max_span >= 5
                else "below average"
            )
        else:
            interp = (
                "excellent"
                if max_span >= 6
                else "good"
                if max_span >= 5
                else "average"
                if max_span >= 4
                else "below average"
            )
        return self._record(user_id, test_type, raw, normalized, interp)

    def score_trail_making(
        self, user_id: str, time_s: float, errors: int = 0, version: str = "A"
    ) -> TestResult:
        """Record trail completion time with a five-second penalty per error.

        Parameters
        ----------
        user_id : str
            Account whose assessment history receives the result.
        time_s : float
            Elapsed seconds before penalties.
        errors : int
            Number of errors, zero by default.
            Optional.
        version : str
            The default ``"A"`` selects the A reference times and baseline.
            All other values select the B task.
            Optional.

        Returns
        -------
        TestResult
            Penalised seconds and a score clipped to 0–100. Faster times yield
            higher scores, with 50 at the selected task's reference mean.
        """
        test_type = TestType.TRAIL_MAKING_A if version == "A" else TestType.TRAIL_MAKING_B
        mean = _TRAIL_A_MEAN_S if version == "A" else _TRAIL_B_MEAN_S
        sd = _TRAIL_A_SD if version == "A" else _TRAIL_B_SD
        penalized = time_s + errors * 5.0
        z = (mean - penalized) / sd
        normalized = max(0.0, min(100.0, 50.0 + 15.0 * z))
        raw = penalized
        interp = (
            "excellent" if normalized >= 75 else "average" if normalized >= 40 else "below average"
        )
        return self._record(user_id, test_type, raw, normalized, interp)

    def score_verbal_fluency(
        self, user_id: str, word_count: int, duration_s: float = 60.0
    ) -> TestResult:
        """Record a word count and score the rate in words per minute.

        Parameters
        ----------
        user_id : str
            Account whose assessment history receives the result.
        word_count : int
            Words produced during the timed task.
        duration_s : float
            Task duration in seconds, 60 by default.
            Optional.

        Returns
        -------
        TestResult
            The original word count and a normalised score that reaches 100
            at 25 words per minute.

        Notes
        -----
        ``ZeroDivisionError`` — If the task duration is zero.
        """
        rate = word_count / (duration_s / 60.0)
        normalized = min(100.0, (rate / 25.0) * 100.0)
        raw = float(word_count)
        interp = (
            "excellent"
            if rate >= 20
            else "good"
            if rate >= 15
            else "average"
            if rate >= 10
            else "below average"
        )
        return self._record(user_id, TestType.VERBAL_FLUENCY, raw, normalized, interp)

    def score_stroop(
        self,
        user_id: str,
        congruent_time_s: float,
        incongruent_time_s: float,
        errors: int = 0,
    ) -> TestResult:
        """Score Stroop Color-Word test. Interference = incongruent - congruent time."""
        interference = incongruent_time_s - congruent_time_s
        # Normative: mean interference ~12s, SD ~5s (Stroop 1935, Jensen & Rohwer 1966)
        z = (12.0 - interference) / 5.0
        normalized = max(0.0, min(100.0, 50.0 + 15.0 * z))
        normalized = max(0.0, normalized - errors * 3.0)
        interp = (
            "excellent"
            if normalized >= 75
            else "good"
            if normalized >= 55
            else "average"
            if normalized >= 40
            else "below average"
        )
        return self._record(user_id, TestType.STROOP, round(interference, 2), normalized, interp)

    def score_n_back(
        self,
        user_id: str,
        hits: int,
        misses: int,
        false_alarms: int,
        n_level: int = 2,
        total_trials: int | None = None,
    ) -> TestResult:
        """Score N-Back working memory task. d-prime sensitivity metric.

        The false-alarm rate needs the number of non-target trials. When the
        total trial count is supplied it is computed exactly (total − targets);
        otherwise a balanced target/non-target design is assumed (the common
        N-Back layout) rather than inventing a non-target count.
        """
        total_targets = hits + misses
        if total_trials is not None and total_trials > total_targets:
            total_non = total_trials - total_targets
        else:
            total_non = max(1, total_targets)  # balanced-design assumption
        hit_rate = min(0.99, max(0.01, hits / max(1, total_targets)))
        fa_rate = min(0.99, max(0.01, false_alarms / total_non))
        # Signal-detection sensitivity d' = Φ⁻¹(hit_rate) − Φ⁻¹(fa_rate), the
        # inverse-normal transform (probit), replacing the former logit
        # approximation which has the wrong curve.
        d_prime = stats.normal_ppf(hit_rate) - stats.normal_ppf(fa_rate)
        # Scale: d'=0 chance, d'=2 good, d'=4 excellent (Haatveit et al. 2010)
        normalized = max(0.0, min(100.0, d_prime / 4.0 * 100.0))
        raw = round(d_prime, 2)
        n_label = f"{n_level}-back"
        interp = (
            f"excellent {n_label}"
            if d_prime >= 3.0
            else f"good {n_label}"
            if d_prime >= 2.0
            else f"average {n_label}"
            if d_prime >= 1.0
            else f"below average {n_label}"
        )
        return self._record(user_id, TestType.N_BACK, raw, normalized, interp)

    def score_clock_drawing(
        self,
        user_id: str,
        contour_ok: bool,
        numbers_present: bool,
        numbers_order: bool,
        numbers_position: bool,
        hands_present: bool,
        hands_correct_time: bool,
    ) -> TestResult:
        """Score Clock Drawing Test (Shulman 6-point scale). Target time: 10 past 11."""
        # Shulman et al. 1993 — 6 binary criteria → 0-6 composite
        criteria = [
            contour_ok,
            numbers_present,
            numbers_order,
            numbers_position,
            hands_present,
            hands_correct_time,
        ]
        raw = sum(criteria)
        normalized = (raw / 6.0) * 100.0
        interp = (
            "normal"
            if raw >= 5
            else "mild impairment"
            if raw >= 3
            else "moderate impairment"
            if raw >= 2
            else "severe impairment"
        )
        return self._record(user_id, TestType.CLOCK_DRAWING, float(raw), normalized, interp)

    def score_adas_cog(
        self,
        user_id: str,
        word_recall_errors: int,
        naming_errors: int,
        command_errors: int,
        constructional_errors: int,
        ideational_errors: int,
        orientation_errors: int,
        word_recognition_errors: int,
    ) -> TestResult:
        """Score ADAS-Cog 7-subtest composite (Rosen et al. 1984). Range 0-70, lower is better."""
        raw_sum = (
            word_recall_errors
            + naming_errors
            + command_errors
            + constructional_errors
            + ideational_errors
            + orientation_errors
            + word_recognition_errors
        )
        raw = min(70.0, max(0.0, float(raw_sum)))
        # Invert: 0 errors = 100%, 70 errors = 0%
        normalized = ((70.0 - raw) / 70.0) * 100.0
        interp = (
            "normal cognition"
            if raw <= 10
            else "mild impairment"
            if raw <= 25
            else "moderate impairment"
            if raw <= 45
            else "severe impairment"
        )
        return self._record(user_id, TestType.ADAS_COG, raw, normalized, interp)

    def score_cdr_sb(
        self,
        user_id: str,
        memory: float,
        orientation: float,
        judgment: float,
        community: float,
        home_hobbies: float,
        personal_care: float,
    ) -> TestResult:
        """Score CDR Sum of Boxes (Morris 1993). Each domain 0-3, total 0-18, lower is better."""
        raw = memory + orientation + judgment + community + home_hobbies + personal_care
        raw = min(18.0, max(0.0, raw))
        normalized = ((18.0 - raw) / 18.0) * 100.0
        interp = (
            "no impairment"
            if raw == 0
            else "questionable"
            if raw <= 0.5
            else "very mild"
            if raw <= 4.0
            else "mild"
            if raw <= 9.0
            else "moderate"
            if raw <= 15.0
            else "severe"
        )
        return self._record(user_id, TestType.CDR_SB, raw, normalized, interp)

    def erase_user(self, user_id: str) -> int:
        """Remove the account's scored assessments and return the count."""
        return len(self._results.pop(user_id, ()))

    def get_results(self, user_id: str) -> list[TestResult]:
        """Return the user's results in recording order, or an empty list.

        The list is a shallow copy. Reordering it leaves the battery's order
        intact, while its entries refer to the stored results.
        """
        return list(self._results.get(user_id, []))

    def get_baseline(self, user_id: str, test_type: TestType) -> TestResult | None:
        """Return the first recorded result for this user and test type.

        Return ``None`` if no matching result remains in the battery.
        """
        for r in self._results.get(user_id, []):
            if r.test_type == test_type:
                return r
        return None

    def _record(
        self, user_id: str, test_type: TestType, raw: float, normalized: float, interp: str
    ) -> TestResult:
        """Compare with the first score of the same type, then append the result.

        Compute the relative change before rounding the new normalised score.
        Only a positive baseline permits a percentage comparison.
        """
        baseline = self.get_baseline(user_id, test_type)
        change = None
        if baseline is not None and baseline.normalized_score > 0:
            change = ((normalized - baseline.normalized_score) / baseline.normalized_score) * 100.0
            change = round(change, 1)
        result = TestResult(
            result_id=uuid.uuid4().hex[:16],
            user_id=user_id,
            test_type=test_type,
            raw_score=round(raw, 2),
            normalized_score=round(normalized, 1),
            baseline_score=baseline.normalized_score if baseline else None,
            change_pct=change,
            interpretation=interp,
            timestamp=datetime.now(UTC).isoformat(),
        )
        self._results.setdefault(user_id, []).append(result)
        return result
