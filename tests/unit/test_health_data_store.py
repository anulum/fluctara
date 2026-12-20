# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Health observation store
"""What the store keeps per account: ownership, consent, de-duplication and its bounds."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from fluctara.health_data.consent import ConsentRefused
from fluctara.health_data.observations import ObservationRefused, Provenance
from fluctara.health_data.store import (
    MAX_CONSENTS_PER_ACCOUNT,
    MAX_OBSERVATIONS_PER_ACCOUNT,
    ConsentLimitReached,
    ConsentMissing,
    HealthDataStore,
    ObservationLimitReached,
)


def _moment(hours_ago: float = 0.0) -> str:
    """Return an ISO 8601 moment that far in the past, with an offset."""
    return (datetime.now(UTC) - timedelta(hours=hours_ago)).isoformat()


@pytest.fixture
def store() -> HealthDataStore:
    """Return a store holding its state in memory."""
    return HealthDataStore()


class TestSelfReport:
    def test_a_record_belongs_to_the_account_that_made_it(self, store: HealthDataStore) -> None:
        """Another account cannot read, count or delete it."""
        mine = store.record_self_report("alice", type_id="mood", started_at=_moment(1), value=6.0)
        assert store.get_observation("alice", mine["id"]) is not None
        assert store.get_observation("mallory", mine["id"]) is None
        assert store.count_observations("mallory") == 0
        assert store.delete_observation("mallory", mine["id"]) is False
        assert store.delete_observation("alice", mine["id"]) is True
        assert store.count_observations("alice") == 0

    def test_a_refused_observation_is_not_stored(self, store: HealthDataStore) -> None:
        """A value outside its bounds leaves the account's record untouched."""
        with pytest.raises(ObservationRefused):
            store.record_self_report("alice", type_id="mood", started_at=_moment(1), value=99.0)
        assert store.count_observations("alice") == 0

    def test_the_account_is_bounded(self, store: HealthDataStore) -> None:
        """The full allowance is isolated by account and deletion releases one slot."""
        moment = _moment(1)

        def record(owner: str) -> str:
            return str(
                store.record_self_report(owner, type_id="mood", started_at=moment, value=5.0)["id"]
            )

        first = record("alice")
        for _ in range(MAX_OBSERVATIONS_PER_ACCOUNT - 1):
            record("alice")
        with pytest.raises(ObservationLimitReached):
            record("alice")
        assert store.count_observations("alice") == MAX_OBSERVATIONS_PER_ACCOUNT
        record("bob")
        assert store.count_observations("bob") == 1
        assert not store.delete_observation("bob", first)
        assert store.delete_observation("alice", first)
        assert store.count_observations("alice") == MAX_OBSERVATIONS_PER_ACCOUNT - 1
        record("alice")
        with pytest.raises(ObservationLimitReached):
            record("alice")


class TestConsent:
    def test_a_consent_is_listed_for_its_owner_only(self, store: HealthDataStore) -> None:
        """Consents are per account, like the observations they permit."""
        store.grant_consent("alice", source="Oura", scope=["mood"])
        assert len(store.list_consents("alice")) == 1
        assert store.list_consents("mallory") == []

    def test_a_refused_consent_is_not_stored(self, store: HealthDataStore) -> None:
        """An unknown type in the scope leaves nothing behind."""
        with pytest.raises(ConsentRefused):
            store.grant_consent("alice", source="oura", scope=["telepathy"])
        assert store.list_consents("alice") == []

    def test_consents_are_bounded(self, store: HealthDataStore) -> None:
        """Withdrawing consent preserves its record and does not free a slot."""
        first = store.grant_consent("alice", source="oura", scope=["mood"])
        for _ in range(MAX_CONSENTS_PER_ACCOUNT - 1):
            store.grant_consent("alice", source="oura", scope=["mood"])
        assert store.withdraw_consent("alice", first["id"]) is not None
        with pytest.raises(ConsentLimitReached):
            store.grant_consent("alice", source="whoop", scope=["mood"])
        assert len(store.list_consents("alice")) == MAX_CONSENTS_PER_ACCOUNT
        store.grant_consent("bob", source="whoop", scope=["mood"])
        assert len(store.list_consents("bob")) == 1

    def test_withdrawing_someone_elses_consent_finds_nothing(self, store: HealthDataStore) -> None:
        """A foreign consent id answers the same as a missing one."""
        granted = store.grant_consent("alice", source="oura", scope=["mood"])
        assert store.withdraw_consent("mallory", granted["id"]) is None
        assert store.withdraw_consent("alice", "con_missing") is None
        withdrawn = store.withdraw_consent("alice", granted["id"])
        assert withdrawn is not None
        assert withdrawn["revoked_at"] is not None


class TestImport:
    def test_an_import_needs_an_active_consent(self, store: HealthDataStore) -> None:
        """Without consent nothing is kept, and a withdrawal stops further imports."""
        with pytest.raises(ConsentMissing):
            store.import_observation(
                "alice",
                type_id="hrv_rmssd",
                source="oura",
                source_record_id="r1",
                started_at=_moment(2),
                value=40.0,
            )
        granted = store.grant_consent("alice", source="oura", scope=["hrv_rmssd"])
        kept = store.import_observation(
            "alice",
            type_id="hrv_rmssd",
            source="Oura",
            source_record_id="r1",
            started_at=_moment(2),
            value=40.0,
        )
        assert kept["consent_id"] == granted["id"]
        assert kept["provenance"] == "connected_app"

        store.withdraw_consent("alice", granted["id"])
        with pytest.raises(ConsentMissing):
            store.import_observation(
                "alice",
                type_id="hrv_rmssd",
                source="oura",
                source_record_id="r2",
                started_at=_moment(1),
                value=41.0,
            )

    def test_the_same_source_record_is_kept_once(self, store: HealthDataStore) -> None:
        """A resynchronisation that repeats a record adds nothing."""
        store.grant_consent("alice", source="oura", scope=["steps"])
        first = store.import_observation(
            "alice",
            type_id="steps",
            source="oura",
            source_record_id="day-1",
            started_at=_moment(5),
            value=8000.0,
        )
        again = store.import_observation(
            "alice",
            type_id="steps",
            source="oura",
            source_record_id="day-1",
            started_at=_moment(5),
            value=8000.0,
        )
        assert again["id"] == first["id"]
        assert store.count_observations("alice") == 1

    def test_a_repeat_is_recognised_among_other_records(self, store: HealthDataStore) -> None:
        """The stored record is found even when the account holds others before it."""
        store.grant_consent("alice", source="oura", scope=["steps"])
        first = store.import_observation(
            "alice",
            type_id="steps",
            source="oura",
            source_record_id="day-1",
            started_at=_moment(30),
            value=8000.0,
        )
        second = store.import_observation(
            "alice",
            type_id="steps",
            source="oura",
            source_record_id="day-2",
            started_at=_moment(5),
            value=9000.0,
        )
        repeated = store.import_observation(
            "alice",
            type_id="steps",
            source="oura",
            source_record_id="day-1",
            started_at=_moment(30),
            value=8000.0,
        )
        assert repeated["id"] == first["id"]
        assert second["id"] != first["id"]
        assert store.count_observations("alice") == 2

    def test_a_record_without_an_identifier_is_kept_each_time(self, store: HealthDataStore) -> None:
        """A source that names no record identifier cannot be de-duplicated, and we say so."""
        store.grant_consent("alice", source="oura", scope=["steps"])
        for _ in range(2):
            store.import_observation(
                "alice",
                type_id="steps",
                source="oura",
                source_record_id="",
                started_at=_moment(5),
                value=8000.0,
                provenance=Provenance.DEVICE,
            )
        assert store.count_observations("alice") == 2


class TestListing:
    def test_observations_come_back_newest_first(self, store: HealthDataStore) -> None:
        """The order is by when the observation happened, not when it was entered."""
        older = store.record_self_report("alice", type_id="mood", started_at=_moment(10), value=4.0)
        newer = store.record_self_report("alice", type_id="mood", started_at=_moment(1), value=8.0)
        listed = [record["id"] for record in store.list_observations("alice")]
        assert listed == [newer["id"], older["id"]]

    def test_a_window_and_a_type_filter_select(self, store: HealthDataStore) -> None:
        """Filtering by type and window returns only what matches both."""
        store.record_self_report("alice", type_id="mood", started_at=_moment(50), value=4.0)
        recent = store.record_self_report("alice", type_id="mood", started_at=_moment(2), value=8.0)
        store.record_self_report("alice", type_id="energy", started_at=_moment(2), value=5.0)
        since = (datetime.now(UTC) - timedelta(hours=6)).isoformat()
        until = datetime.now(UTC).isoformat()
        selected = store.list_observations("alice", types=["mood"], since=since, until=until)
        assert [record["id"] for record in selected] == [recent["id"]]

    def test_the_page_is_bounded_by_the_limit(self, store: HealthDataStore) -> None:
        """A caller gets at most what it asked for."""
        for hours in range(5):
            store.record_self_report(
                "alice", type_id="mood", started_at=_moment(hours + 1), value=5.0
            )
        assert len(store.list_observations("alice", limit=2)) == 2
