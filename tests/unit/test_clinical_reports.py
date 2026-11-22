# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Clinical Reports

from __future__ import annotations

from typing import Any

from fluctara.clinical.reports import ReportGenerator, SessionSummary


def _gen() -> Any:
    return ReportGenerator()


def test_generate_empty_sessions() -> None:
    report = _gen().generate("u1", "Patient A", [], {})
    assert report.user_id == "u1"
    assert len(report.recommendations) >= 1
    assert "begin" in report.recommendations[0].lower()


def test_generate_with_sessions() -> None:
    sessions = [
        SessionSummary("s1", "deep_focus", 30.0, "A", 78.0, 92.0),
        SessionSummary("s2", "deep_focus", 30.0, "B", 65.0, 80.0),
    ]
    report = _gen().generate("u1", "Patient B", sessions, {})
    assert len(report.sessions) == 2
    assert len(report.cpt_codes) > 0


def test_outcome_trends() -> None:
    outcomes = {
        "PHQ-9": [("2026-03-01", 15.0), ("2026-03-15", 10.0)],
    }
    report = _gen().generate("u1", "Patient C", [], outcomes)
    assert len(report.outcomes) == 1
    assert report.outcomes[0].change == -5.0
    assert report.outcomes[0].interpretation == "improved"


def test_worsening_triggers_recommendation() -> None:
    sessions = [
        SessionSummary("s1", "p", 30.0, "A", 80.0, 90.0),
    ]
    outcomes = {
        "GAD-7": [("2026-03-01", 5.0), ("2026-03-15", 12.0)],
    }
    report = _gen().generate("u1", "Patient D", sessions, outcomes)
    rec_text = " ".join(report.recommendations)
    assert "worsening" in rec_text.lower() or "review" in rec_text.lower()


def test_cpt_codes_for_30min() -> None:
    sessions = [SessionSummary("s1", "p", 30.0)]
    report = _gen().generate("u1", "P", sessions, {})
    codes = [c["code"] for c in report.cpt_codes]
    assert "90875" in codes


def test_icd10_passthrough() -> None:
    report = _gen().generate("u1", "P", [], {}, icd10_codes=["F32", "F41"])
    assert report.icd10_codes == ["F32", "F41"]


def test_to_json() -> None:
    sessions = [SessionSummary("s1", "p", 20.0)]
    report = _gen().generate("u1", "P", sessions, {})
    json_str = _gen().to_json(report)
    assert '"report_id"' in json_str
    assert '"disclaimer"' in json_str


def test_low_evs_recommendation() -> None:
    sessions = [SessionSummary(f"s{i}", "p", 30.0, "D", 30.0, 40.0) for i in range(6)]
    report = _gen().generate("u1", "P", sessions, {})
    rec_text = " ".join(report.recommendations).lower()
    assert "adjustment" in rec_text or "recalibration" in rec_text


def test_higher_is_better_trends_single_point_and_default_continuation_plan() -> None:
    """Higher-is-better scales, single scores, mid-band EVS grades and >=5 sessions work."""

    sessions = [
        SessionSummary("s1", "focus", 30.0, "A", 80.0, 90.0),
        SessionSummary("s2", "focus", 30.0, "A", 81.0, 88.0),
        SessionSummary("s3", "focus", 30.0, "B", 68.0, 75.0),
        SessionSummary("s4", "focus", 30.0, "B", 67.0, 74.0),
        SessionSummary("s5", "focus", 30.0, "C", 55.0, 62.0),
    ]
    outcomes = {
        "WHO-5": [("2026-03-01", 40.0), ("2026-03-15", 55.0)],
        "PSQI-WELLNESS": [("2026-03-01", 60.0), ("2026-03-15", 60.0)],
        "SINGLE": [("2026-03-01", 10.0)],
    }
    report = _gen().generate("u1", "Patient E", sessions, outcomes)
    by_instrument = {trend.instrument: trend for trend in report.outcomes}
    assert by_instrument["WHO-5"].interpretation == "improved"
    assert by_instrument["PSQI-WELLNESS"].interpretation == "stable"
    assert by_instrument["SINGLE"].change is None
    assert by_instrument["SINGLE"].interpretation == ""
    assert report.recommendations == ["Continue current treatment plan"]

    declined = _gen().generate(
        "u1",
        "Patient F",
        sessions,
        {"WHO-5": [("2026-03-01", 60.0), ("2026-03-15", 45.0)]},
    )
    assert declined.outcomes[0].interpretation == "worsened"
    assert any("WHO-5" in rec for rec in declined.recommendations)
