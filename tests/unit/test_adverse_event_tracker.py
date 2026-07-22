# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Adverse Event Tracker
"""Tests for the clinical adverse-event tracker.

Covers recording an event with its returned record and persisted retrieval, the
invalid-severity fallback to ``mild``, optional notes, and the rate computation
with its symptom/severity breakdowns and the empty short-circuit. Each test runs
against a fresh in-memory SQLite database.

This is the dedicated per-class test surface for ``AdverseEventTracker`` in
``clinical/outcomes.py`` (the module's ``OutcomeTracker`` is owned by
test_outcome_tracker.py). Relocated from the dissolved test_unprecedented_features.py
bucket, which was the only cover of this class.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from fluctara.clinical.outcomes import AdverseEventTracker


@pytest.fixture
def tracker() -> Iterator[AdverseEventTracker]:
    aet = AdverseEventTracker()
    yield aet
    aet.close()


def test_record_and_list(tracker: AdverseEventTracker) -> None:
    ae = tracker.record("headache", "mild", session_id="s1")
    assert ae.symptom == "headache"
    assert ae.severity == "mild"
    assert ae.session_id == "s1"
    events = tracker.list_recent()
    assert len(events) == 1
    assert events[0].id == ae.id


def test_invalid_severity_defaults_to_mild(tracker: AdverseEventTracker) -> None:
    ae = tracker.record("dizziness", "extreme")
    assert ae.severity == "mild"


def test_notes_stored(tracker: AdverseEventTracker) -> None:
    ae = tracker.record("tinnitus", "mild", notes="transient, resolved in 5 min")
    assert ae.notes == "transient, resolved in 5 min"
    assert tracker.list_recent()[0].notes == "transient, resolved in 5 min"


def test_rate_computation(tracker: AdverseEventTracker) -> None:
    tracker.record("headache", "mild")
    tracker.record("nausea", "moderate")
    rate = tracker.rate(last_n_sessions=10)
    assert rate["total"] == 2
    assert rate["rate_pct"] == 20.0
    assert rate["by_symptom"]["headache"] == 1
    assert rate["by_severity"]["moderate"] == 1


def test_empty_rate(tracker: AdverseEventTracker) -> None:
    rate = tracker.rate()
    assert rate["total"] == 0
    assert rate["rate_pct"] == 0.0
    assert rate["by_symptom"] == {}
    assert rate["by_severity"] == {}
