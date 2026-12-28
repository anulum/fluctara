# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Personal wellness tracker routes
"""The tracker records a person's own observations, with provenance, consent and a real day."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, insert

from fluctara.db import field_seal
from fluctara.db.engine import get_session
from fluctara.db.orm.shared import GenericStore
from fluctara.health_data.observations import OBSERVATION_TYPES, Provenance, build_observation
from fluctara.health_data.store import (
    MAX_CONSENTS_PER_ACCOUNT,
    MAX_OBSERVATIONS_PER_ACCOUNT,
    HealthDataStore,
)
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from tests.account_clock import zone_at_noon

pytestmark = pytest.mark.usefixtures("grant_biometrics")


@pytest.fixture(scope="module")
def app_client() -> TestClient:
    """Return one application shared by the accounts in these tests."""
    return TestClient(create_app())


#: Accounts are unique per test, so one test's records never appear in another's answers.
_ACCOUNTS: dict[str, str] = {}


def _account(label: str) -> str:
    """Return a fresh account identifier for this label, stable within one test module run."""
    return _ACCOUNTS.setdefault(label, f"{label}_{uuid.uuid4().hex[:8]}")


def _as(client: TestClient, account: str) -> dict[str, str]:
    """Return the headers that authenticate one account."""
    del client
    return {"Authorization": f"Bearer {create_token(_account(account), _AUTH_SECRET)}"}


def _moment(hours_ago: float = 0.0) -> str:
    """Return an ISO 8601 moment that far in the past, carrying an offset."""
    return (datetime.now(UTC) - timedelta(hours=hours_ago)).isoformat()


def _record(client: TestClient, account: str, **body: Any) -> Any:
    """Exercise the authenticated submission after a real, isolated grant."""
    grant = client.post(
        "/api/v1/privacy/consent",
        headers=_as(client, account),
        json={"purpose": "PUR-BIOMETRIC", "granted": True},
    )
    assert grant.status_code == 200
    return client.post("/api/v1/health-data/observations", json=body, headers=_as(client, account))


class TestTypes:
    """The catalogue describes every accepted observation type."""

    def test_types_publish_unit_bounds_and_direction(self, app_client: TestClient) -> None:
        """Every type the store accepts is published with what a caller needs to send one."""
        body = app_client.get("/api/v1/health-data/types", headers=_as(app_client, "types")).json()
        published = {entry["type"] for entry in body["types"]}
        assert published == set(OBSERVATION_TYPES)
        mood = next(e for e in body["types"] if e["type"] == "mood")
        assert mood["unit"] == "rating 0-10"
        assert (mood["minimum"], mood["maximum"]) == (0.0, 10.0)
        assert mood["direction"] == "higher_is_better"
        stress = next(e for e in body["types"] if e["type"] == "stress")
        assert stress["direction"] == "lower_is_better"
        sleep = next(e for e in body["types"] if e["type"] == "sleep_session")
        assert sleep["kind"] == "interval"


class TestSelfReport:
    """Reports carry validated measurements and provenance."""

    def test_a_recorded_value_carries_where_it_came_from(self, app_client: TestClient) -> None:
        """A self-reported observation names its provenance and what permits keeping it."""
        answer = _record(app_client, "alice", type="mood", started_at=_moment(1), value=7.0)
        assert answer.status_code == 201
        record = answer.json()
        assert record["type"] == "mood"
        assert record["value"] == 7.0
        assert record["unit"] == "rating 0-10"
        assert record["provenance"] == "self_report"
        assert record["consent_basis"] == "entered by the account holder"
        assert record["consent_id"] is None
        assert record["recorded_at"]

    @pytest.mark.parametrize(
        ("body", "message"),
        [
            ({"type": "mood", "value": 11.0}, "mood above 10.0 rating 0-10"),
            ({"type": "mood", "value": -1.0}, "mood below 0.0 rating 0-10"),
            ({"type": "mood"}, "mood needs a value"),
            ({"type": "meal", "value": 2.0}, "meal carries no value"),
            ({"type": "sleep_session"}, "sleep_session needs an end"),
            ({"type": "not_a_type", "value": 1.0}, "unknown observation type: not_a_type"),
        ],
    )
    def test_a_value_outside_its_rules_is_refused(
        self, app_client: TestClient, body: dict[str, Any], message: str
    ) -> None:
        """Each rule of the observation model is answered with 400 and the reason."""
        answer = _record(app_client, "alice", started_at=_moment(1), **body)
        assert (answer.status_code, answer.json()) == (400, {"detail": message})

    def test_a_moment_without_an_offset_is_refused(self, app_client: TestClient) -> None:
        """A moment with no time zone cannot be placed in a day, so it is refused."""
        answer = _record(
            app_client, "alice", type="mood", started_at="2026-09-16T07:00:00", value=5.0
        )
        assert (answer.status_code, answer.json()) == (
            400,
            {"detail": "started_at needs a time zone offset"},
        )

    def test_an_observation_in_the_future_is_refused(self, app_client: TestClient) -> None:
        """A tracker records what happened, not what will."""
        answer = _record(app_client, "alice", type="mood", started_at=_moment(-2), value=5.0)
        assert (answer.status_code, answer.json()) == (
            400,
            {"detail": "an observation cannot be timed in the future"},
        )

    def test_an_interval_is_recorded_with_both_ends(self, app_client: TestClient) -> None:
        """A night of sleep carries a start and an end."""
        answer = _record(
            app_client,
            "alice",
            type="sleep_session",
            started_at=_moment(9),
            ended_at=_moment(1),
            value=28_800.0,
        )
        assert answer.status_code == 201
        assert answer.json()["kind"] == "interval"
        assert answer.json()["ended_at"]

    def test_an_interval_that_ends_before_it_starts_is_refused(
        self, app_client: TestClient
    ) -> None:
        """An impossible window is refused rather than stored and shown."""
        answer = _record(
            app_client, "alice", type="sleep_session", started_at=_moment(1), ended_at=_moment(9)
        )
        assert (answer.status_code, answer.json()) == (
            400,
            {"detail": "an interval ends after it starts"},
        )


class TestOwnership:
    """Only the owner may read or change a record."""

    def test_one_account_never_sees_another(self, app_client: TestClient) -> None:
        """Observations, reads and deletes are the caller's own."""
        mine = _record(app_client, "owner", type="energy", started_at=_moment(2), value=6.0).json()
        listed = app_client.get(
            "/api/v1/health-data/observations", headers=_as(app_client, "stranger")
        ).json()
        assert all(record["id"] != mine["id"] for record in listed["observations"])
        assert (
            app_client.get(
                f"/api/v1/health-data/observations/{mine['id']}",
                headers=_as(app_client, "stranger"),
            ).status_code
            == 404
        )
        assert (
            app_client.delete(
                f"/api/v1/health-data/observations/{mine['id']}",
                headers=_as(app_client, "stranger"),
            ).status_code
            == 404
        )
        assert (
            app_client.get(
                f"/api/v1/health-data/observations/{mine['id']}", headers=_as(app_client, "owner")
            ).status_code
            == 200
        )

    def test_the_owner_can_delete_their_own_record(self, app_client: TestClient) -> None:
        """Deleting removes the record and a second delete reports there is none."""
        mine = _record(app_client, "deleter", type="focus", started_at=_moment(1), value=8.0).json()
        first = app_client.delete(
            f"/api/v1/health-data/observations/{mine['id']}", headers=_as(app_client, "deleter")
        )
        assert first.status_code == 200
        assert first.json()["deleted"] is True
        second = app_client.delete(
            f"/api/v1/health-data/observations/{mine['id']}", headers=_as(app_client, "deleter")
        )
        assert second.status_code == 404

    def test_the_routes_need_a_token(self) -> None:
        """No route answers without authentication."""
        anon = TestClient(create_app())
        assert anon.get("/api/v1/health-data/observations").status_code == 401
        assert anon.get("/api/v1/health-data/types").status_code == 401
        assert anon.post("/api/v1/health-data/observations", json={}).status_code == 401


class TestToday:
    """Calendar days follow the requested time zone."""

    def test_the_day_is_the_callers_day(self, app_client: TestClient) -> None:
        """Today runs from local midnight to local midnight in the zone the caller names."""
        _record(app_client, "day", type="mood", started_at=_moment(1), value=5.0)
        answer = app_client.get(
            "/api/v1/health-data/today",
            params={"time_zone": "Pacific/Kiritimati"},
            headers=_as(app_client, "day"),
        )
        assert answer.status_code == 200
        first = answer.json()
        other = app_client.get(
            "/api/v1/health-data/today",
            params={"time_zone": "Pacific/Niue"},
            headers=_as(app_client, "day"),
        ).json()
        # The two zones are a day apart, so their windows differ.
        assert first["day_start"] != other["day_start"]
        assert first["time_zone"] == "Pacific/Kiritimati"

    def test_an_unknown_zone_is_refused(self, app_client: TestClient) -> None:
        """A zone this system does not know is 400, not a silent fall back to the server's."""
        answer = app_client.get(
            "/api/v1/health-data/today",
            params={"time_zone": "Mars/Olympus"},
            headers=_as(app_client, "day"),
        )
        assert (answer.status_code, answer.json()) == (
            400,
            {"detail": "unknown time zone: Mars/Olympus"},
        )

    def test_today_groups_the_callers_records_by_type(self, app_client: TestClient) -> None:
        """Each type the caller recorded today appears with its own observations."""
        now = datetime.now(UTC)
        zone = zone_at_noon(now.hour)
        local = now.astimezone(ZoneInfo(zone))
        started_at = local.replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
        mood = _record(app_client, "grouped", type="mood", started_at=started_at, value=6.0)
        energy = _record(app_client, "grouped", type="energy", started_at=started_at, value=7.0)
        assert (mood.status_code, energy.status_code) == (201, 201)
        body = app_client.get(
            "/api/v1/health-data/today",
            params={"time_zone": zone},
            headers=_as(app_client, "grouped"),
        ).json()
        assert set(body["by_type"]) >= {"mood", "energy"}
        assert body["count"] >= 2


class TestTrends:
    """Directions and sample counts reflect the selected metric."""

    def test_a_trend_is_worded_by_the_types_direction(self, app_client: TestClient) -> None:
        """Rising stress is worded as declining, as it is everywhere else in the product."""
        for index, value in enumerate((2.0, 4.0, 6.0, 8.0)):
            _record(app_client, "trend", type="stress", started_at=_moment(10 - index), value=value)
        body = app_client.get(
            "/api/v1/health-data/trends/stress", headers=_as(app_client, "trend")
        ).json()
        assert body["direction"] == "lower_is_better"
        assert body["trend"] == "declining"
        assert body["sample_size"] == 4
        assert body["change_pct"] is not None
        assert "least-squares" in body["basis"]

    def test_one_reading_is_not_a_trend(self, app_client: TestClient) -> None:
        """A single value cannot show a direction, and the answer says so."""
        _record(app_client, "lonely", type="mood", started_at=_moment(1), value=5.0)
        body = app_client.get(
            "/api/v1/health-data/trends/mood", headers=_as(app_client, "lonely")
        ).json()
        assert body["trend"] == "insufficient_data"
        assert body["sample_size"] == 1

    def test_an_event_type_has_no_trend(self, app_client: TestClient) -> None:
        """A meal records what happened, not a value, so a trend over it is refused."""
        answer = app_client.get("/api/v1/health-data/trends/meal", headers=_as(app_client, "trend"))
        assert answer.status_code == 409
        assert "carries no metric" in answer.json()["detail"]

    def test_an_unknown_type_is_refused(self, app_client: TestClient) -> None:
        """A type we do not keep is 400."""
        answer = app_client.get(
            "/api/v1/health-data/trends/not_a_type", headers=_as(app_client, "trend")
        )
        assert (answer.status_code, answer.json()) == (
            400,
            {"detail": "unknown observation type: not_a_type"},
        )


class TestConsent:
    """Source permissions can be granted and withdrawn."""

    def test_a_consent_names_its_source_and_scope(self, app_client: TestClient) -> None:
        """Granting records the source, the types and when it was granted."""
        answer = app_client.post(
            "/api/v1/health-data/consents",
            json={"source": "Oura", "scope": ["hrv_rmssd", "sleep_session"]},
            headers=_as(app_client, "consenter"),
        )
        assert answer.status_code == 201
        record = answer.json()
        assert record["source"] == "oura"
        assert record["scope"] == ["hrv_rmssd", "sleep_session"]
        assert record["granted_at"]
        assert record["revoked_at"] is None

    def test_an_unknown_type_cannot_be_consented_to(self, app_client: TestClient) -> None:
        """A consent covering something we do not record is refused."""
        answer = app_client.post(
            "/api/v1/health-data/consents",
            json={"source": "oura", "scope": ["telepathy"]},
            headers=_as(app_client, "consenter"),
        )
        assert (answer.status_code, answer.json()) == (
            400,
            {"detail": "unknown observation type: telepathy"},
        )

    def test_withdrawing_stops_imports_and_says_what_it_did_not_do(
        self, app_client: TestClient
    ) -> None:
        """A withdrawal is recorded, and the answer is clear that it deletes nothing."""
        granted = app_client.post(
            "/api/v1/health-data/consents",
            json={"source": "whoop", "scope": ["heart_rate"]},
            headers=_as(app_client, "withdrawer"),
        ).json()
        answer = app_client.delete(
            f"/api/v1/health-data/consents/{granted['id']}", headers=_as(app_client, "withdrawer")
        )
        assert answer.status_code == 200
        body = answer.json()
        assert body["consent"]["revoked_at"] is not None
        assert body["imports_stopped"] is True
        assert body["erasure_route"].startswith("/api/v1/privacy/")

    def test_a_consent_of_another_account_is_not_found(self, app_client: TestClient) -> None:
        """Withdrawing someone else's consent is the same 404 a missing one gives."""
        granted = app_client.post(
            "/api/v1/health-data/consents",
            json={"source": "oura", "scope": ["steps"]},
            headers=_as(app_client, "consent_owner"),
        ).json()
        answer = app_client.delete(
            f"/api/v1/health-data/consents/{granted['id']}",
            headers=_as(app_client, "consent_stranger"),
        )
        assert answer.status_code == 404

    def test_consents_are_listed_for_their_owner_only(self, app_client: TestClient) -> None:
        """Each account lists its own consents and no one else's."""
        app_client.post(
            "/api/v1/health-data/consents",
            json={"source": "oura", "scope": ["steps"]},
            headers=_as(app_client, "lister"),
        )
        mine = app_client.get(
            "/api/v1/health-data/consents", headers=_as(app_client, "lister")
        ).json()
        theirs = app_client.get(
            "/api/v1/health-data/consents", headers=_as(app_client, "lister_stranger")
        ).json()
        assert mine["count"] >= 1
        assert theirs["count"] == 0


class TestFiltering:
    """Windows select observations by type and start instant."""

    def test_repeated_hour_order_and_bounds(self, app_client: TestClient) -> None:
        """The second occurrence of 02:15 follows the first 02:45 when clocks go back."""
        headers = _as(app_client, "fold")
        path = "/api/v1/health-data/observations"
        earlier = "2025-10-26T02:45:00+02:00"
        later = "2025-10-26T02:15:00+01:00"
        for stamp, value in ((earlier, 2), (later, 8)):
            assert (
                _record(app_client, "fold", type="mood", started_at=stamp, value=value).status_code
                == 201
            )
        newest = app_client.get(path, headers=headers, params={"limit": 1}).json()
        assert [row["started_at"] for row in newest["observations"]] == [later]
        instant = "2025-10-26T00:45:00Z"
        page = app_client.get(
            path, headers=headers, params={"since": instant, "until": instant}
        ).json()
        assert [row["started_at"] for row in page["observations"]] == [earlier]
        trend = app_client.get(
            "/api/v1/health-data/trends/mood", headers=headers, params={"since": instant}
        ).json()
        assert trend["sample_size"] == 2
        assert trend["change_pct"] > 0

    @pytest.mark.parametrize(
        ("path", "field", "value"),
        [("observations", "until", "unknown"), ("trends/mood", "since", "2025-10-26T01:00:00")],
    )
    def test_invalid_window(
        self, app_client: TestClient, path: str, field: str, value: str
    ) -> None:
        """Bad query bounds are refused even when the caller has no observations."""
        response = app_client.get(
            f"/api/v1/health-data/{path}",
            params={field: value},
            headers=_as(app_client, "badwindow"),
        )
        assert response.status_code == 400
        assert field in response.json()["detail"]

    def test_today_across_offsets(self, app_client: TestClient) -> None:
        """Local midnight includes the same instant in UTC and excludes a moment just before."""
        headers = _as(app_client, "boundary")
        path = "/api/v1/health-data/today"
        # Keep the test away from midnight in the requested zone even during a date change.
        zone = "Pacific/Kiritimati" if 12 <= datetime.now(UTC).hour <= 17 else "Asia/Tokyo"
        params = {"time_zone": zone}
        day = app_client.get(path, headers=headers, params=params).json()
        midnight = datetime.fromisoformat(day["day_start"]).astimezone(UTC)
        for stamp, value in ((midnight - timedelta(microseconds=1), 3), (midnight, 7)):
            assert (
                _record(
                    app_client, "boundary", type="mood", started_at=stamp.isoformat(), value=value
                ).status_code
                == 201
            )
        today = app_client.get(path, headers=headers, params=params).json()
        assert [r["value"] for r in today["by_type"]["mood"]] == [7]

    def test_observations_are_filtered_by_type_and_window(self, app_client: TestClient) -> None:
        """A caller can ask for one type within a window and gets only those."""
        _record(app_client, "filter", type="mood", started_at=_moment(48), value=4.0)
        recent = _record(app_client, "filter", type="mood", started_at=_moment(2), value=8.0).json()
        _record(app_client, "filter", type="energy", started_at=_moment(2), value=5.0)
        since = (datetime.now(UTC) - timedelta(hours=6)).isoformat()
        body = app_client.get(
            "/api/v1/health-data/observations",
            params={"type": ["mood"], "since": since},
            headers=_as(app_client, "filter"),
        ).json()
        assert [record["id"] for record in body["observations"]] == [recent["id"]]


class TestLimits:
    """The last slot is usable at each account limit."""

    @pytest.fixture(scope="class", autouse=True)
    @classmethod
    def quota_accounts(cls) -> Iterator[None]:
        """Remove only the two quota histories so later suites never scan the large batch."""
        owners = [_account("capped"), _account("capped_consent")]
        yield
        with get_session() as db:
            db.execute(
                delete(GenericStore).where(
                    GenericStore.engine == "health_data", GenericStore.user_id.in_(owners)
                )
            )
            db.commit()

    def test_recording_beyond_the_cap_is_refused(self, app_client: TestClient) -> None:
        """An account at its observation limit is told to delete some, not silently dropped."""
        owner = _account("capped")
        # Load validated history in batches to avoid 50,000 individual count queries.
        field_seal.ensure_writable()
        encode = field_seal.seal if field_seal.phi_seal_enabled() else str
        start = datetime.now(UTC) - timedelta(days=2)
        with get_session() as db:
            for offset in range(0, MAX_OBSERVATIONS_PER_ACCOUNT - 1, 500):
                rows = []
                for index in range(offset, min(offset + 500, MAX_OBSERVATIONS_PER_ACCOUNT - 1)):
                    stamp = (start - timedelta(seconds=index)).isoformat()
                    record = build_observation(
                        observation_id=f"obs_{uuid.uuid4().hex[:16]}",
                        type_id="mood",
                        provenance=Provenance.SELF_REPORT,
                        started_at=stamp,
                        recorded_at=stamp,
                        value=5.0,
                    )
                    rows.append(
                        dict(
                            engine="health_data",
                            entity_type="observation",
                            entity_id=record["id"],
                            user_id=owner,
                            data_json=encode(json.dumps(record)),
                        )
                    )
                db.execute(insert(GenericStore), rows)
            db.commit()
            store = HealthDataStore(db)
            assert store.count_observations(owner) == MAX_OBSERVATIONS_PER_ACCOUNT - 1
            assert store.get_observation(owner, record["id"]) == record
        first = _record(app_client, "capped", type="mood", started_at=_moment(2), value=5.0)
        assert first.status_code == 201
        second = _record(app_client, "capped", type="mood", started_at=_moment(1), value=6.0)
        assert second.status_code == 409
        assert "delete some" in second.json()["detail"]
        page = app_client.get(
            "/api/v1/health-data/observations",
            headers=_as(app_client, "capped"),
            params={"limit": 1},
        ).json()
        assert [row["id"] for row in page["observations"]] == [first.json()["id"]]

    def test_granting_beyond_the_cap_is_refused(self, app_client: TestClient) -> None:
        """An account at its consent limit is refused with the limit named."""
        with get_session() as db:
            store = HealthDataStore(db)
            for _ in range(MAX_CONSENTS_PER_ACCOUNT - 1):
                store.grant_consent(_account("capped_consent"), source="oura", scope=["mood"])
            db.commit()
        headers = _as(app_client, "capped_consent")
        first = app_client.post(
            "/api/v1/health-data/consents",
            json={"source": "oura", "scope": ["mood"]},
            headers=headers,
        )
        assert first.status_code == 201
        second = app_client.post(
            "/api/v1/health-data/consents",
            json={"source": "whoop", "scope": ["mood"]},
            headers=headers,
        )
        assert second.status_code == 409
        assert "consent records" in second.json()["detail"]
        listed = app_client.get("/api/v1/health-data/consents", headers=headers).json()
        assert listed["count"] == MAX_CONSENTS_PER_ACCOUNT


class TestMoodJournalProjection:
    """Entries the mood journal owns are shown in the tracker without being copied."""

    @pytest.fixture(autouse=True)
    def _choices(self, grant_biometrics: Callable[[str], None]) -> None:
        """Give each journal test an isolated ledger."""
        self._grant = grant_biometrics

    def _log_mood(self, client: TestClient, account: str, **body: Any) -> Any:
        """Record one mood-journal entry with the account's explicit consent."""
        self._grant(_account(account))
        return client.post(
            "/api/v1/therapy/mood/entry",
            json={"score": 7, "energy": 6, "anxiety": 3, "sleep_hours": 7.5, **body},
            headers=_as(client, account),
        )

    def test_a_journal_entry_appears_as_observations(self, app_client: TestClient) -> None:
        """One entry becomes mood, energy, anxiety and hours slept, each marked as projected."""
        assert self._log_mood(app_client, "journal").status_code == 200
        body = app_client.get(
            "/api/v1/health-data/observations", headers=_as(app_client, "journal")
        ).json()
        projected = [r for r in body["observations"] if r.get("projected_from")]
        assert {r["type"] for r in projected} == {"mood", "energy", "anxiety", "sleep_duration"}
        mood = next(r for r in projected if r["type"] == "mood")
        assert mood["value"] == 7.0
        assert mood["provenance"] == "self_report"
        assert mood["source"] == "mood_journal"
        assert mood["projected_from"]["route"] == "/api/v1/therapy/mood/entries"

    def test_journal_and_reports_share_offset_order(self, app_client: TestClient) -> None:
        """A newer journal entry wins the page even if the earlier report reads later."""
        headers = _as(app_client, "mixed")
        path = "/api/v1/health-data/observations"
        prior = (datetime.now(UTC) - timedelta(hours=1)).astimezone(ZoneInfo("Asia/Tokyo"))
        assert (
            _record(
                app_client, "mixed", type="mood", value=4, started_at=prior.isoformat()
            ).status_code
            == 201
        )
        assert self._log_mood(app_client, "mixed").status_code == 200
        page = app_client.get(path, headers=headers, params={"type": "mood", "limit": 1}).json()
        (latest,) = page["observations"]
        assert latest["source"] == "mood_journal"
        exact = (
            datetime.fromisoformat(latest["started_at"])
            .astimezone(ZoneInfo("Pacific/Niue"))
            .isoformat()
        )
        bounded = app_client.get(
            path, headers=headers, params={"type": "mood", "since": exact, "until": exact}
        ).json()
        assert bounded["observations"] == [latest]

    def test_a_projection_is_not_stored(self, app_client: TestClient) -> None:
        """Nothing is written: the tracker's own store still holds only what was entered there."""
        self._log_mood(app_client, "not_stored")
        _record(app_client, "not_stored", type="focus", started_at=_moment(1), value=8.0)
        listed = app_client.get(
            "/api/v1/health-data/observations", headers=_as(app_client, "not_stored")
        ).json()["observations"]
        stored = [r for r in listed if not r.get("projected_from")]
        assert [r["type"] for r in stored] == ["focus"]

    def test_a_projected_entry_is_removed_where_it_lives(self, app_client: TestClient) -> None:
        """Deleting it in the tracker refuses and names the journal, rather than pretending."""
        self._log_mood(app_client, "journal_delete")
        listed = app_client.get(
            "/api/v1/health-data/observations", headers=_as(app_client, "journal_delete")
        ).json()["observations"]
        projected = next(r for r in listed if r.get("projected_from"))
        answer = app_client.delete(
            f"/api/v1/health-data/observations/{projected['id']}",
            headers=_as(app_client, "journal_delete"),
        )
        assert answer.status_code == 409
        assert answer.json()["detail"]["remove_at"] == "/api/v1/therapy/mood/entries"

    def test_a_projected_entry_can_be_read_by_its_owner_only(self, app_client: TestClient) -> None:
        """Reading one by id works for its owner and is a plain 404 for anyone else."""
        self._log_mood(app_client, "journal_read")
        listed = app_client.get(
            "/api/v1/health-data/observations", headers=_as(app_client, "journal_read")
        ).json()["observations"]
        projected = next(r for r in listed if r.get("projected_from"))
        assert (
            app_client.get(
                f"/api/v1/health-data/observations/{projected['id']}",
                headers=_as(app_client, "journal_read"),
            ).status_code
            == 200
        )
        assert (
            app_client.get(
                f"/api/v1/health-data/observations/{projected['id']}",
                headers=_as(app_client, "journal_stranger"),
            ).status_code
            == 404
        )

    def test_a_trend_counts_journal_entries_and_says_how_many(self, app_client: TestClient) -> None:
        """Journal entries take part in a trend, and the answer says how many came from there."""
        for score in (4, 6, 8):
            self._log_mood(app_client, "journal_trend", score=score)
        _record(app_client, "journal_trend", type="mood", started_at=_moment(1), value=9.0)
        body = app_client.get(
            "/api/v1/health-data/trends/mood", headers=_as(app_client, "journal_trend")
        ).json()
        assert body["sample_size"] == 4
        assert body["projected_entries"] == 3
        assert body["trend"] in {"improving", "declining", "stable"}

    def test_today_shows_journal_entries_in_the_callers_day(self, app_client: TestClient) -> None:
        """A journal entry made now is part of today wherever the caller is."""
        zone = zone_at_noon(datetime.now(UTC).hour)
        self._log_mood(app_client, "journal_today")
        body = app_client.get(
            "/api/v1/health-data/today",
            params={"time_zone": zone},
            headers=_as(app_client, "journal_today"),
        ).json()
        assert "mood" in body["by_type"]
        assert any(r.get("projected_from") for r in body["by_type"]["mood"])

    def test_a_window_excludes_a_journal_entry_outside_it(self, app_client: TestClient) -> None:
        """A projection is filtered by the same window as a stored observation."""
        self._log_mood(app_client, "journal_window")
        future_window = (datetime.now(UTC) + timedelta(minutes=1)).isoformat()
        body = app_client.get(
            "/api/v1/health-data/observations",
            params={"since": future_window},
            headers=_as(app_client, "journal_window"),
        ).json()
        assert body["observations"] == []
        past = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()
        recent = app_client.get(
            "/api/v1/health-data/observations",
            params={"since": past, "until": datetime.now(UTC).isoformat()},
            headers=_as(app_client, "journal_window"),
        ).json()
        assert any(r.get("projected_from") for r in recent["observations"])

    def test_an_upper_window_bound_excludes_a_newer_journal_entry(
        self, app_client: TestClient
    ) -> None:
        """An ``until`` cutoff drops newer projected journal entries while keeping earlier ones."""
        earlier = _record(
            app_client, "journal_until", type="mood", started_at=_moment(2), value=5.0
        ).json()
        assert self._log_mood(app_client, "journal_until", score=8).status_code == 200
        cutoff = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()
        body = app_client.get(
            "/api/v1/health-data/observations",
            params={"until": cutoff},
            headers=_as(app_client, "journal_until"),
        ).json()
        assert [record["id"] for record in body["observations"]] == [earlier["id"]]
        assert all(not record.get("projected_from") for record in body["observations"])

    def test_an_unknown_id_is_not_found_among_projections(self, app_client: TestClient) -> None:
        """With journal entries present, an id belonging to neither is still a plain 404."""
        self._log_mood(app_client, "journal_missing")
        assert (
            app_client.get(
                "/api/v1/health-data/observations/obs_missing",
                headers=_as(app_client, "journal_missing"),
            ).status_code
            == 404
        )
        assert (
            app_client.delete(
                "/api/v1/health-data/observations/obs_missing",
                headers=_as(app_client, "journal_missing"),
            ).status_code
            == 404
        )
