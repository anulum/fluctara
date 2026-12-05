# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Health observation rules
"""The rules an observation satisfies before anything stores it."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import NotRequired, TypedDict, Unpack

import pytest

from fluctara.health_data.consent import (
    ConsentRefused,
    covers,
    find_consent,
    is_active,
    new_consent,
    normalise_scope,
    normalise_source,
    withdraw,
)
from fluctara.health_data.observations import (
    MAX_INTERVAL,
    MAX_NOTE_CHARACTERS,
    OBSERVATION_TYPES,
    ObservationKind,
    ObservationRefused,
    Provenance,
    build_observation,
    dedupe_key,
    direction_of,
    observation_type,
)
from fluctara.predictive.metrics import MetricDirection


def _moment(hours_ago: float = 0.0) -> str:
    """Return an ISO 8601 moment that far in the past, with an offset."""
    return (datetime.now(UTC) - timedelta(hours=hours_ago)).isoformat()


class _ObservationFields(TypedDict, total=False):
    """Fields a test replaces on the default observation, typed as the builder takes them."""

    observation_id: str
    type_id: str
    provenance: Provenance
    started_at: str
    recorded_at: str
    value: float | None
    ended_at: str | None
    note: str
    source: str
    source_record_id: str
    consent_id: str | None


class _Observation(TypedDict):
    """Every field the builder receives: the required ones, then the optional ones."""

    observation_id: str
    type_id: str
    provenance: Provenance
    started_at: str
    recorded_at: str
    value: NotRequired[float | None]
    ended_at: NotRequired[str | None]
    note: NotRequired[str]
    source: NotRequired[str]
    source_record_id: NotRequired[str]
    consent_id: NotRequired[str | None]


def _build(**overrides: Unpack[_ObservationFields]) -> dict[str, object]:
    """Build one self-reported mood observation, with fields replaced."""
    fields: _Observation = {
        "observation_id": "obs_1",
        "type_id": "mood",
        "provenance": Provenance.SELF_REPORT,
        "started_at": _moment(1),
        "recorded_at": _moment(0.5),
        "value": 6.0,
        **overrides,
    }
    return build_observation(**fields)


class TestCatalogue:
    def test_every_type_is_complete(self) -> None:
        """Each type names its kind and, when it carries a value, a unit."""
        for type_id, entry in OBSERVATION_TYPES.items():
            assert entry.type_id == type_id
            assert entry.name
            if entry.kind is not ObservationKind.EVENT:
                assert entry.unit

    def test_bounded_types_have_a_usable_range(self) -> None:
        """A bounded type's minimum is below its maximum."""
        for entry in OBSERVATION_TYPES.values():
            if entry.minimum is not None and entry.maximum is not None:
                assert entry.minimum < entry.maximum

    def test_types_reuse_the_existing_metric_registries(self) -> None:
        """Measured types are readings of metrics the product already defines."""
        assert OBSERVATION_TYPES["mood"].definition is not None
        assert OBSERVATION_TYPES["hrv_rmssd"].definition is not None
        assert OBSERVATION_TYPES["meal"].definition is None

    def test_direction_of_known_and_unknown_types(self) -> None:
        """A type's direction is its metric's; anything else is neutral."""
        assert direction_of("mood") is MetricDirection.HIGHER_IS_BETTER
        assert direction_of("stress") is MetricDirection.LOWER_IS_BETTER
        assert direction_of("meal") is MetricDirection.NEUTRAL
        assert direction_of("not_a_type") is MetricDirection.NEUTRAL

    def test_an_unknown_type_is_not_returned(self) -> None:
        """Looking up a type we do not keep answers with nothing."""
        assert observation_type("not_a_type") is None
        assert observation_type("mood") is not None


class TestBuild:
    def test_a_self_report_states_what_permits_it(self) -> None:
        """Entering a value is its own permission, and the record says so."""
        record = _build()
        assert record["provenance"] == "self_report"
        assert record["consent_basis"] == "entered by the account holder"
        assert record["consent_id"] is None
        assert record["dedupe_key"] == ""

    def test_a_session_measurement_states_what_permits_it(self) -> None:
        """A value this service measured during a session says that, and needs no consent."""
        record = _build(provenance=Provenance.SESSION, type_id="hrv_rmssd", value=44.0)
        assert (
            record["consent_basis"] == "measured by this service during the account's own session"
        )

    def test_an_import_names_its_consent_and_its_source(self) -> None:
        """A device reading carries the consent that permits it and a dedupe key."""
        record = _build(
            provenance=Provenance.DEVICE,
            type_id="heart_rate",
            value=62.0,
            source="polar",
            source_record_id="beat-1",
            consent_id="con_1",
        )
        assert record["consent_id"] == "con_1"
        assert record["consent_basis"] == "consent con_1"
        assert record["dedupe_key"] == dedupe_key(
            "heart_rate", Provenance.DEVICE, "polar", "beat-1"
        )

    @pytest.mark.parametrize(
        ("overrides", "message"),
        [
            ({"type_id": "nope"}, "unknown observation type"),
            ({"value": 11.0}, "above 10.0"),
            ({"value": -0.5}, "below 0.0"),
            ({"value": float("nan")}, "finite"),
            ({"value": None}, "needs a value"),
            ({"type_id": "meal"}, "carries no value"),
            ({"started_at": "not-a-date"}, "not an ISO 8601 moment"),
            ({"started_at": "2026-09-16T07:00:00"}, "time zone offset"),
            ({"note": "x" * (MAX_NOTE_CHARACTERS + 1)}, "at most"),
        ],
    )
    def test_each_rule_refuses_with_its_reason(
        self, overrides: _ObservationFields, message: str
    ) -> None:
        """Every refusal names what was wrong."""
        with pytest.raises(ObservationRefused, match=message):
            _build(**overrides)

    def test_an_interval_needs_both_ends_and_a_sane_span(self) -> None:
        """A span ends after it starts and covers at most a day."""
        with pytest.raises(ObservationRefused, match="needs an end"):
            _build(type_id="sleep_session", value=100.0)
        with pytest.raises(ObservationRefused, match="ends after it starts"):
            _build(type_id="sleep_session", value=100.0, started_at=_moment(1), ended_at=_moment(2))
        too_long = (datetime.now(UTC) - MAX_INTERVAL - timedelta(hours=2)).isoformat()
        with pytest.raises(ObservationRefused, match="at most"):
            _build(type_id="sleep_session", value=100.0, started_at=too_long, ended_at=_moment(0.5))
        record = _build(
            type_id="sleep_session", value=28_800.0, started_at=_moment(9), ended_at=_moment(1)
        )
        assert record["ended_at"]

    def test_an_event_carries_no_value_and_needs_none(self) -> None:
        """A meal records that it happened; it has nothing to measure."""
        record = _build(type_id="meal", value=None, note="oats")
        assert record["value"] is None
        assert record["unit"] == ""
        assert record["note"] == "oats"

    def test_a_moment_observation_refuses_an_end(self) -> None:
        """A rating covers a moment, so an end makes no sense for it."""
        with pytest.raises(ObservationRefused, match="covers a moment"):
            _build(ended_at=_moment(0.5))

    def test_the_future_is_refused_for_both_moments(self) -> None:
        """Neither the observation nor its recording may be timed ahead of the clock."""
        with pytest.raises(ObservationRefused, match="future"):
            _build(started_at=_moment(-1))
        with pytest.raises(ObservationRefused, match="future"):
            _build(recorded_at=_moment(-1))

    def test_an_import_without_a_source_or_consent_is_refused(self) -> None:
        """A device reading names both what produced it and what permits keeping it."""
        with pytest.raises(ObservationRefused, match="name their source"):
            _build(provenance=Provenance.DEVICE, consent_id="con_1")
        with pytest.raises(ObservationRefused, match="need a consent record"):
            _build(provenance=Provenance.CONNECTED_APP, source="oura")

    def test_the_same_source_record_makes_the_same_key(self) -> None:
        """Two sources may use the same record identifier without colliding."""
        first = dedupe_key("steps", Provenance.CONNECTED_APP, "oura", "r1")
        again = dedupe_key("steps", Provenance.CONNECTED_APP, "oura", "r1")
        other_source = dedupe_key("steps", Provenance.CONNECTED_APP, "whoop", "r1")
        other_type = dedupe_key("body_mass", Provenance.CONNECTED_APP, "oura", "r1")
        assert first == again
        assert first not in {other_source, other_type}


class TestConsentRules:
    def test_a_source_is_normalised_and_required(self) -> None:
        """Source names are compared in one case, and an empty one is refused."""
        assert normalise_source("  Oura  ") == "oura"
        with pytest.raises(ConsentRefused, match="names the source"):
            normalise_source("   ")
        with pytest.raises(ConsentRefused, match="at most"):
            normalise_source("x" * 100)

    def test_a_scope_holds_known_types_without_repeats(self) -> None:
        """A scope is a set of types we record."""
        assert normalise_scope(["mood", "mood", " steps "]) == ("mood", "steps")
        with pytest.raises(ConsentRefused, match="names the observation types"):
            normalise_scope([])
        with pytest.raises(ConsentRefused, match="unknown observation type"):
            normalise_scope(["telepathy"])
        with pytest.raises(ConsentRefused, match="at most"):
            normalise_scope([f"mood{index}" for index in range(100)])

    def test_a_withdrawal_keeps_the_first_moment(self) -> None:
        """Withdrawing twice does not move the moment consent ended."""
        record = new_consent(
            consent_id="con_1", source="oura", scope=["mood"], granted_at=_moment(3)
        )
        assert is_active(record)
        first = withdraw(record, datetime.now(UTC) - timedelta(hours=1))
        again = withdraw(first, datetime.now(UTC))
        assert not is_active(first)
        assert again["revoked_at"] == first["revoked_at"]

    def test_coverage_needs_an_active_consent_for_that_source_and_type(self) -> None:
        """A consent covers only what it names, and only while it stands."""
        record = new_consent(
            consent_id="con_1", source="oura", scope=["mood", "steps"], granted_at=_moment(3)
        )
        assert covers(record, "oura", "mood")
        assert not covers(record, "oura", "heart_rate")
        assert not covers(record, "whoop", "mood")
        assert not covers(withdraw(record, datetime.now(UTC)), "oura", "mood")

    def test_finding_a_consent_returns_the_covering_one(self) -> None:
        """The first active consent that covers the pair is returned, or nothing."""
        withdrawn = withdraw(
            new_consent(consent_id="c1", source="oura", scope=["mood"], granted_at=_moment(5)),
            datetime.now(UTC),
        )
        active = new_consent(consent_id="c2", source="oura", scope=["mood"], granted_at=_moment(4))
        assert find_consent([withdrawn, active], "oura", "mood") is active
        assert find_consent([withdrawn], "oura", "mood") is None


class TestProjections:
    """Records the tracker does not own are shown without being copied."""

    def test_one_entry_becomes_the_fields_it_carries(self) -> None:
        """Each field of a mood entry becomes its own observation, timed at the entry."""
        from fluctara.health_data.projections import mood_entries_as_observations

        projected = mood_entries_as_observations(
            [
                {
                    "id": "m1",
                    "score": 7,
                    "energy": 6,
                    "anxiety": 3,
                    "sleep_hours": 7.5,
                    "timestamp": "2026-09-16T08:30:00+02:00",
                }
            ]
        )
        assert [record["type"] for record in projected] == [
            "mood",
            "energy",
            "anxiety",
            "sleep_duration",
        ]
        assert all(record["started_at"] == "2026-09-16T08:30:00+02:00" for record in projected)
        assert all(record["provenance"] == "self_report" for record in projected)
        assert all(record["source"] == "mood_journal" for record in projected)

    def test_a_missing_field_yields_nothing_for_it(self) -> None:
        """An entry without a field produces no observation of that type, and none invented."""
        from fluctara.health_data.projections import mood_entries_as_observations

        projected = mood_entries_as_observations(
            [{"id": "m1", "score": 5, "timestamp": "2026-09-16T08:30:00+02:00"}]
        )
        assert [record["type"] for record in projected] == ["mood"]

    def test_an_entry_without_an_identity_or_a_moment_is_skipped(self) -> None:
        """A record we cannot place in time, or name, is not shown at all."""
        from fluctara.health_data.projections import mood_entries_as_observations

        assert (
            mood_entries_as_observations([{"score": 5, "timestamp": "2026-09-16T08:30:00+02:00"}])
            == []
        )
        assert mood_entries_as_observations([{"id": "m1", "score": 5}]) == []

    def test_a_field_we_do_not_record_is_skipped(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A projection of a type this service does not keep produces nothing."""
        from fluctara.health_data import projections

        monkeypatch.setattr(projections, "MOOD_FIELDS", (("score", "not_a_type"),))
        assert (
            projections.mood_entries_as_observations(
                [{"id": "m1", "score": 5, "timestamp": "2026-09-16T08:30:00+02:00"}]
            )
            == []
        )

    def test_a_projection_names_where_its_original_lives(self) -> None:
        """A stored observation is not projected and names no other route."""
        from fluctara.health_data.projections import (
            is_projected,
            mood_entries_as_observations,
            owning_route,
        )

        projected = mood_entries_as_observations(
            [{"id": "m1", "score": 5, "timestamp": "2026-09-16T08:30:00+02:00"}]
        )[0]
        assert is_projected(projected)
        assert owning_route(projected) == "/api/v1/therapy/mood/entries"

        stored = _build()
        assert not is_projected(stored)
        assert owning_route(stored) == ""
        assert owning_route({"projected_from": "not a mapping"}) == ""
