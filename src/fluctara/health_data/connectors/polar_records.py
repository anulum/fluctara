# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Polar AccessLink v3 observations
"""Read the two bounded lists documented at https://www.polar.com/accesslink-api/.

Activity days and continuous pulse samples use local device clocks without an
offset. Sleep pulse averages only carry a clock time. Neither supplies a safe
instant for comparison with the consent boundary.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, date, datetime, timedelta, timezone
from typing import Any

import httpx

from fluctara.health_data.connectors.core import (
    MAX_CURSOR_CHARS,
    MAX_PAGE_RECORDS,
    ConnectorRefused,
    ImportRecord,
    SyncPage,
)
from fluctara.health_data.observations import MAX_INTERVAL

POLAR_TYPES = {
    "activity_session": "exercises",
    "sleep_duration": "sleep",
    "sleep_score": "sleep",
    "sleep_session": "sleep",
}
_PATHS = {"exercises": "/v3/exercises", "sleep": "/v3/users/sleep"}
_CLOCK = r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?"
_OFFSET = r"(?:Z|[+-](?:(?:0[0-9]|1[0-3]):[0-5][0-9]|14:00))"


def polar_scopes(scope: tuple[str, ...]) -> tuple[str, ...]:
    """Require a supported tracker selection before requesting Polar's single scope."""
    if not scope or not set(scope).issubset(POLAR_TYPES):
        raise ConnectorRefused("unsupported Polar scope")
    return ("accesslink.read_all",)


def _utc(instant: datetime) -> str:
    """Use canonical UTC for observations and resume bounds."""
    return instant.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _instant(value: str) -> datetime:
    """Accept only an explicit, known offset on a Polar sleep timestamp."""
    if not re.fullmatch(_CLOCK + _OFFSET, value) or value.endswith("-00:00"):
        raise ConnectorRefused("invalid Polar timestamp")
    return datetime.fromisoformat(value).astimezone(UTC)


def _duration(value: str) -> timedelta:
    """Parse fixed ISO time units without rounding fractional seconds."""
    match = re.fullmatch(
        r"PT(?:([0-9]{1,2})H)?(?:([0-9]{1,4})M)?(?:([0-9]{1,5})(?:[.,]([0-9]{1,6}))?S)?",
        value,
    )
    if not match or value == "PT":
        raise ConnectorRefused("invalid Polar exercise duration")
    hours, minutes, seconds, fraction = match.groups("0")
    return timedelta(
        hours=int(hours),
        minutes=int(minutes),
        seconds=int(seconds),
        microseconds=int(fraction.ljust(6, "0")),
    )


def _interval(point: dict[str, Any], kind: str) -> tuple[str, datetime, datetime] | None:
    """Resolve a provider interval without guessing an offset or a local date."""
    if kind == "sleep":
        # GET /v3/users/sleep/{date} identifies the night even if its times change.
        day = date.fromisoformat(point["date"]).isoformat()
        if day != point["date"]:
            raise ConnectorRefused("invalid Polar sleep date")
        start = _instant(point["sleep_start_time"])
        return f"sleep/{day}", start, _instant(point["sleep_end_time"])
    offset = point.get("start_time_utc_offset")
    if offset is None:
        return None
    if type(offset) is not int or abs(offset) > 14 * 60:
        raise ConnectorRefused("invalid Polar exercise offset")
    if not re.fullmatch(_CLOCK, point["start_time"]):
        raise ConnectorRefused("invalid Polar local start")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", point["id"]):
        raise ConnectorRefused("invalid Polar exercise id")
    local = datetime.fromisoformat(point["start_time"])
    start = local.replace(tzinfo=timezone(timedelta(minutes=offset))).astimezone(UTC)
    return f"exercise/{point['id']}", start, start + _duration(point["duration"])


def _reading(
    point: dict[str, Any], key: str, source: str, start: datetime, end: datetime
) -> ImportRecord | None:
    """Distinguish the sleep interval from actual time asleep and the Polar score."""
    seconds = (end - start).total_seconds()
    if key in ("activity_session", "sleep_session"):
        return ImportRecord(key, source, _utc(start), seconds, _utc(end))
    if key == "sleep_duration":
        awake = point.get("total_interruption_duration")
        if awake is None:
            return None
        if type(awake) is not int or not 0 <= awake <= seconds:
            raise ConnectorRefused("invalid Polar sleep interruptions")
        return ImportRecord(key, source, _utc(start), (seconds - awake) / 3600)
    score = point.get("sleep_score")
    if score is None:
        return None
    if type(score) is not int or not 1 <= score <= 100:
        raise ConnectorRefused("invalid Polar sleep score")
    return ImportRecord(key, source, _utc(start), float(score))


class PolarAdapter:
    """Read one complete AccessLink collection per page without optional samples."""

    provider: str = "polar"

    def __init__(
        self,
        client: httpx.Client,
        scope: tuple[str, ...],
        start: datetime,
        end: datetime,
        health_user_id: str,
    ) -> None:
        """Freeze a tracker grant, Polar account and UTC scan bounds.

        Parameters
        ----------
        client : httpx.Client
            Caller-owned client based at https://www.polaraccesslink.com/.
        scope : tuple[str, ...]
            Tracker types from the active consent.
        start : datetime
            Inclusive grant boundary with timezone offset.
        end : datetime
            Exclusive scan horizon with timezone offset.
        health_user_id : str
            Polar user identifier from the account binding.

        Raises
        ------
        ConnectorRefused
            If the user, selected types or bounds cannot be used.
        """
        polar_scopes(scope)
        if start.utcoffset() is None or end.utcoffset() is None:
            raise ConnectorRefused("Polar window requires timezone offsets")
        self._start = start.astimezone(UTC)
        self._end = end.astimezone(UTC)
        if self._start >= self._end or not re.fullmatch(r"[1-9][0-9]{0,18}", health_user_id):
            raise ConnectorRefused("invalid Polar grant")
        self._client = client
        self._identity = health_user_id
        self._keys = tuple(sorted(set(scope)))
        self._kinds = tuple(dict.fromkeys(POLAR_TYPES[key] for key in self._keys))
        self._prefix = f"{','.join(self._keys)}|{_utc(self._start)}|"

    def _decode(self, cursor: str) -> tuple[datetime, int]:
        """Reject stale, malformed and scope-changing continuations."""
        try:
            if len(cursor) > MAX_CURSOR_CHARS or not cursor.startswith(self._prefix):
                raise ValueError
            upper, pos = cursor[len(self._prefix) :].split("|")
            horizon = _instant(upper)
            if not self._start < horizon <= self._end or pos not in ("1", "2"):
                raise ValueError
            if int(pos) > len(self._kinds):
                raise ValueError
            return horizon, int(pos)
        except ValueError, OverflowError:
            raise ConnectorRefused("incompatible Polar cursor") from None

    def in_progress(self, cursor: str | None) -> bool:
        """Report whether the frozen scan has an unread collection."""
        return cursor is not None and self._decode(cursor)[1] < len(self._kinds)

    def replay_cursor(self, since: datetime, cursor: str | None) -> str | None:
        """Restart completed lists in full because neither accepts a date filter."""
        if since.utcoffset() is None or self.in_progress(cursor):
            raise ConnectorRefused("cannot replay an unfinished scan or a local time")
        return None

    def _fetch(self, access_token: str, kind: str) -> list[dict[str, Any]]:
        """Read a bounded response without following redirects or requesting samples."""
        if str(self._client.base_url) not in (
            "https://www.polaraccesslink.com",
            "https://www.polaraccesslink.com/",
        ):
            raise ConnectorRefused("invalid Polar endpoint")
        with self._client.stream(
            "GET",
            _PATHS[kind],
            headers={
                "Authorization": f"Bearer {access_token}",
                "Accept": "application/json",
                "Accept-Encoding": "identity",
                "User-Agent": "Fluctara/1",
            },
            follow_redirects=False,
        ) as response:
            if response.status_code != 200:
                raise ConnectorRefused("unexpected Polar response")
            payload = bytearray()
            for chunk in response.iter_raw():
                if len(payload) + len(chunk) > 2_097_152:
                    raise ConnectorRefused("oversized Polar page")
                payload.extend(chunk)
        body = json.loads(payload)
        if kind == "sleep":
            if not isinstance(body, dict) or "error" in body:
                raise ConnectorRefused("invalid Polar sleep response")
            body = body["nights"]
        if not isinstance(body, list) or len(body) > MAX_PAGE_RECORDS:
            raise ConnectorRefused("invalid Polar collection")
        return body

    def _records(
        self, point: dict[str, Any], kind: str, keys: tuple[str, ...], horizon: datetime
    ) -> list[ImportRecord]:
        """Check any supplied owner URL as data only and enforce whole-interval consent."""
        if not isinstance(point, dict):
            raise ConnectorRefused("invalid Polar record")
        if "polar_user" in point and not re.fullmatch(
            rf"https://(?:www\.)?polaraccesslink(?:\.com)?/v3/users/{self._identity}",
            point["polar_user"],
        ):
            raise ConnectorRefused("Polar record owner mismatch")
        interval = _interval(point, kind)
        if interval is None:
            return []
        source, start, end = interval
        if not timedelta(0) < end - start <= MAX_INTERVAL:
            raise ConnectorRefused("invalid Polar interval")
        if start < self._start or end >= horizon:
            return []
        return [
            record
            for key in keys
            if (record := _reading(point, key, source, start, end)) is not None
        ]

    def fetch_page(self, access_token: str, cursor: str | None) -> SyncPage:
        """Finish pending collections before revisiting late uploads on a new scan."""
        horizon, index = self._decode(cursor) if cursor is not None else (self._end, 0)
        if index == len(self._kinds):
            if horizon == self._end:
                return SyncPage((), cursor, False)
            horizon, index = self._end, 0
        kind = self._kinds[index]
        keys = tuple(key for key in self._keys if POLAR_TYPES[key] == kind)
        try:
            points = self._fetch(access_token, kind)
            if len(points) * len(keys) > MAX_PAGE_RECORDS:
                raise ConnectorRefused("oversized Polar observation set")
            rows = tuple(row for p in points for row in self._records(p, kind, keys, horizon))
        except httpx.HTTPError, KeyError, TypeError, ValueError, OverflowError, RecursionError:
            raise ConnectorRefused("Polar page refused") from None
        after = f"{self._prefix}{_utc(horizon)}|{index + 1}"
        skipped = len(points) * len(keys) - len(rows)
        return SyncPage(rows, after, index + 1 < len(self._kinds), skipped=skipped)
