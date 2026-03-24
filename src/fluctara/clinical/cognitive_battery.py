# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""GENUS cognitive battery: face-name, digit span, trail making, verbal fluency."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum


class TestType(StrEnum):
    FACE_NAME = "face_name"
    DIGIT_SPAN_FORWARD = "digit_span_forward"
    DIGIT_SPAN_BACKWARD = "digit_span_backward"
    TRAIL_MAKING_A = "trail_making_a"
    TRAIL_MAKING_B = "trail_making_b"
    VERBAL_FLUENCY = "verbal_fluency"


# Normative data
_TRAIL_A_MEAN_S = 29.0
_TRAIL_A_SD = 10.0
_TRAIL_B_MEAN_S = 75.0
_TRAIL_B_SD = 25.0
_DIGIT_MAX_SPAN = 9
_FACE_NAME_PAIRS = 8


@dataclass
class TestResult:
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
        raw = correct / max(total, 1)
        normalized = raw * 100.0
        interp = (
            "excellent" if normalized >= 87.5 else "good" if normalized >= 62.5 else "below average"
        )
        return self._record(user_id, TestType.FACE_NAME, raw, normalized, interp)

    def score_digit_span(
        self, user_id: str, max_span: int, direction: str = "forward"
    ) -> TestResult:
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

    def get_results(self, user_id: str) -> list[TestResult]:
        return list(self._results.get(user_id, []))

    def get_baseline(self, user_id: str, test_type: TestType) -> TestResult | None:
        for r in self._results.get(user_id, []):
            if r.test_type == test_type:
                return r
        return None

    def _record(
        self, user_id: str, test_type: TestType, raw: float, normalized: float, interp: str
    ) -> TestResult:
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
