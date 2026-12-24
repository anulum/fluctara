# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Withings measurements and daily summaries
"""Import Withings data as documented at https://developer.withings.com/api-reference/.

Getmeas groups can mix consented readings and unrelated measures. Select
by measurement type and scale the integer using its own decimal exponent.
Daily step totals require the provider's civil date and time zone.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from fluctara.health_data.connectors.core import (
    MAX_CURSOR_CHARS,
    MAX_PAGE_RECORDS,
    ConnectorRefused,
    ImportRecord,
    SyncPage,
)
from fluctara.health_data.connectors.withings_sleep import sleep_fields, sleep_record
from fluctara.health_data.observations import OBSERVATION_TYPES

WITHINGS_TYPES = {
    "body_mass": "1",
    "heart_rate": "4",
    "steps": "16",
    "sleep_session": "44",
    "sleep_duration": "44",
    "respiratory_rate": "44",
    "sleep_score": "44",
}
_MEASURES = {"body_mass": 1, "heart_rate": 11}
_PATHS = {"measuregrps": "/measure", "activities": "/v2/measure", "series": "/v2/sleep"}
_DAY = timedelta(days=1)


def withings_scopes(scope: tuple[str, ...]) -> tuple[str, ...]:
    """Return just the Withings permissions for the requested tracker types."""
    if not scope or not set(scope).issubset(WITHINGS_TYPES):
        raise ConnectorRefused("unsupported Withings scope")
    return tuple(sorted({"user.metrics" if key in _MEASURES else "user.activity" for key in scope}))


def _collection(key: str) -> str:
    """Group tracker types sharing a Withings response array."""
    if key in _MEASURES:
        return "measuregrps"
    return "activities" if key == "steps" else "series"


def _utc(moment: datetime) -> str:
    """Serialise a UTC instant for cursor storage or import."""
    return moment.isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class _Window:
    """Fixed UTC bounds and numeric pagination state for one collection."""

    start: datetime
    end: datetime
    horizon: datetime
    index: int = 0
    page: int = 0
    offset: int = 0

    def form(self, kind: str, keys: tuple[str, ...]) -> dict[str, str]:
        """Pad civil dates for local offsets while retaining physical import bounds."""
        if kind == "measuregrps":
            fields = {
                "action": "getmeas",
                "category": "1",
                "meastypes": ",".join(str(_MEASURES[key]) for key in keys),
                "startdate": str(math.floor(self.start.timestamp())),
                "enddate": str(math.ceil(self.end.timestamp())),
            }
        else:
            activity = kind == "activities"
            fields = {
                "action": "getactivity" if activity else "getsummary",
                "startdateymd": (self.start.date() - _DAY).isoformat(),
                "enddateymd": (self.end.date() + 2 * _DAY).isoformat(),
                "data_fields": "steps" if activity else sleep_fields(keys),
            }
        if self.offset:
            fields["offset"] = str(self.offset)
        return fields


def _integer(value: object) -> int:
    """Refuse booleans and values outside a signed 64-bit field."""
    if type(value) is not int or not -(2**63) <= value < 2**63:
        raise ConnectorRefused("invalid Withings integer")
    return value


def _record(key: str, identity: str, start: datetime, value: float) -> ImportRecord | None:
    """Omit individual values outside the tracker range without clamping them."""
    entry = OBSERVATION_TYPES[key]
    if entry.minimum is not None and value < entry.minimum:
        return None
    if entry.maximum is not None and value > entry.maximum:
        return None
    return ImportRecord(key, identity, _utc(start), value)


def _steps(point: dict[str, Any], window: _Window) -> ImportRecord | None:
    """Keep only whole local days, including 23- and 25-hour clock changes."""
    day = date.fromisoformat(point["date"])
    zone = ZoneInfo(point["timezone"])
    start = datetime.combine(day, time.min, zone).astimezone(UTC)
    end = datetime.combine(day + _DAY, time.min, zone).astimezone(UTC)
    if not window.start <= start < window.end or not start < end <= window.horizon:
        return None
    return _record("steps", f"activity/{day}", start, _integer(point["steps"]))


def _reading(key: str, point: dict[str, Any], window: _Window) -> ImportRecord | None:
    """Select one unambiguous device reading from a real measurement group."""
    if key == "steps":
        return _steps(point, window)
    if key not in _MEASURES:
        return sleep_record(key, point, window.start, window.end, window.horizon)
    if _integer(point["category"]) != 1 or _integer(point["attrib"]) not in (0, 5, 7, 8):
        return None
    start = datetime.fromtimestamp(_integer(point["date"]), UTC)
    if not window.start <= start < window.end:
        return None
    group = _integer(point["grpid"])
    if group <= 0:
        raise ConnectorRefused("invalid Withings measurement group")
    code = _MEASURES[key]
    matches = [row for row in point["measures"] if _integer(row["type"]) == code]
    if not matches:
        return None
    (row,) = matches
    exponent = _integer(row["unit"])
    if not -18 <= exponent <= 18:
        raise ConnectorRefused("invalid Withings scale")
    # Round once when converting the provider's decimal to a tracker float.
    value = float(f"{_integer(row['value'])}e{exponent}")
    return _record(key, f"measure/{group}/{code}", start, value)


class WithingsAdapter:
    """Read one bounded Withings collection page at a time."""

    provider: str = "withings"

    def __init__(
        self,
        client: httpx.Client,
        scope: tuple[str, ...],
        start: datetime,
        end: datetime,
    ) -> None:
        """Freeze the granted types and scan bounds.

        Parameters
        ----------
        client : httpx.Client
            Caller-owned client based at https://wbsapi.withings.net/.
        scope : tuple[str, ...]
            Tracker types from the active consent.
        start : datetime
            Inclusive grant boundary with timezone offset.
        end : datetime
            Exclusive scan horizon with timezone offset.

        Raises
        ------
        ConnectorRefused
            If the grant or its time window cannot be used.
        """
        withings_scopes(scope)
        if start.utcoffset() is None or end.utcoffset() is None:
            raise ConnectorRefused("Withings window requires timezone offsets")
        self._start = start.astimezone(UTC)
        self._end = end.astimezone(UTC)
        if self._start >= self._end:
            raise ConnectorRefused("empty Withings window")
        self._client = client
        self._keys = tuple(sorted(set(scope)))
        collections = {_collection(key) for key in self._keys}
        self._types = tuple(kind for kind in _PATHS if kind in collections)
        self._scope = ",".join(self._keys)

    def _chunk(self, start: datetime, horizon: datetime) -> _Window:
        """Keep padded date requests within seven calendar days."""
        span = 3 * _DAY
        return _Window(start, start + min(span, horizon - start), horizon)

    def _encode(self, window: _Window) -> str:
        """Bind the bounded continuation to the consent scope."""
        parts = (
            self._scope,
            _utc(window.start),
            _utc(window.horizon),
            str(window.index),
            str(window.page),
            str(window.offset),
        )
        return "|".join(parts)

    def _decode(self, cursor: str) -> _Window:
        """Validate scope, time bounds and offset before contacting Withings."""
        try:
            scope, lower, upper, pos, number, token = cursor.split("|")
            start, horizon = datetime.fromisoformat(lower), datetime.fromisoformat(upper)
            if start.utcoffset() != timedelta(0) or horizon.utcoffset() != timedelta(0):
                raise ValueError
            index, page, offset = int(pos), int(number), int(token)
            if (
                len(cursor) > MAX_CURSOR_CHARS
                or scope != self._scope
                or not self._start <= start < horizon <= self._end
                or not 0 <= index <= len(self._types)
                or not 0 <= page < 32
                or not 0 <= offset < 2**31
                or bool(page) != bool(offset)
                or (index == len(self._types) and offset)
            ):
                raise ValueError
            return replace(self._chunk(start, horizon), index=index, page=page, offset=offset)
        except ValueError, TypeError, OverflowError:
            raise ConnectorRefused("incompatible Withings cursor") from None

    def in_progress(self, cursor: str | None) -> bool:
        """Report whether the frozen scan has remaining collections or pages."""
        return cursor is not None and self._decode(cursor).index < len(self._types)

    def replay_cursor(self, since: datetime, cursor: str | None) -> str | None:
        """Revisit changes without skipping pending data or crossing the grant."""
        if cursor is None:
            return None
        previous = self._decode(cursor)
        if previous.index < len(self._types) or since.utcoffset() is None:
            raise ConnectorRefused("cannot replay an unfinished window or a local time")
        start = max(self._start, min(previous.end, since.astimezone(UTC)))
        return self._encode(self._chunk(start, self._end)) if start < self._end else cursor

    def fetch_page(self, access_token: str, cursor: str | None) -> SyncPage:
        """Validate the destination, page and continuation before advancing."""
        window = self._decode(cursor) if cursor is not None else self._chunk(self._start, self._end)
        if window.index == len(self._types):
            if window.end == self._end:
                return SyncPage((), cursor, False)
            # Revisit late device uploads and recently scored nights.
            # Overlap only a completed scan, never a continuation page.
            window = self._chunk(max(self._start, window.end - 2 * _DAY), self._end)
        if str(self._client.base_url) not in (
            "https://wbsapi.withings.net",
            "https://wbsapi.withings.net/",
        ):
            raise ConnectorRefused("invalid Withings endpoint")
        kind = self._types[window.index]
        keys = tuple(key for key in self._keys if _collection(key) == kind)
        try:
            with self._client.stream(
                "POST",
                _PATHS[kind],
                data=window.form(kind, keys),
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "User-Agent": "Fluctara/1",
                    "Accept-Encoding": "identity",
                },
                follow_redirects=False,
            ) as response:
                response.raise_for_status()
                payload = bytearray()
                for chunk in response.iter_raw():
                    if len(payload) + len(chunk) > 2_097_152:
                        raise ConnectorRefused("oversized Withings page")
                    payload.extend(chunk)
                return self._page(json.loads(payload), window, keys)
        except (
            httpx.HTTPError,
            KeyError,
            TypeError,
            ValueError,
            OverflowError,
            RecursionError,
            AttributeError,
            OSError,
        ):
            raise ConnectorRefused("Withings page refused") from None

    def _page(self, body: dict[str, Any], window: _Window, keys: tuple[str, ...]) -> SyncPage:
        """Accept only successful Withings envelopes and bounded collections."""
        if _integer(body["status"]) != 0:
            raise ConnectorRefused("Withings status error")
        data = body["body"]
        points = data[self._types[window.index]]
        if not isinstance(points, list) or len(points) * len(keys) > MAX_PAGE_RECORDS:
            raise ConnectorRefused("invalid Withings page size")
        after = self._advance(window, data)
        rows = tuple(
            record
            for point in points
            for key in keys
            if (record := _reading(key, point, window)) is not None
        )
        skipped = len(points) * len(keys) - len(rows)
        return SyncPage(rows, self._encode(after), after.index < len(self._types), skipped=skipped)

    def _advance(self, window: _Window, data: dict[str, Any]) -> _Window:
        """Require numeric offsets to advance within a bounded pagination chain."""
        more = data.get("more", False)
        if not isinstance(more, int) or more not in (0, 1):
            raise ConnectorRefused("invalid Withings pagination flag")
        if more:
            offset = _integer(data["offset"])
            if not window.offset < offset < 2**31 or window.page >= 31:
                raise ConnectorRefused("invalid Withings offset")
            return replace(window, offset=offset, page=window.page + 1)
        after = replace(window, index=window.index + 1, page=0, offset=0)
        if after.index == len(self._types) and window.end < window.horizon:
            return self._chunk(window.end, window.horizon)
        return after
