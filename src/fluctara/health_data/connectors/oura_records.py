# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Oura API v2 observations
"""Read Oura user collections within a fixed grant and UTC window.

The schema at https://cloud.ouraring.com/v2/docs describes average_hrv
without a statistic or unit. It cannot establish an RMSSD measurement.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

import httpx

from fluctara.health_data.connectors.core import (
    MAX_CURSOR_CHARS,
    MAX_PAGE_RECORDS,
    ConnectorRefused,
    ImportRecord,
    SyncPage,
)
from fluctara.health_data.observations import MAX_INTERVAL, OBSERVATION_TYPES

OURA_TYPES = {
    "heart_rate": "heartrate",
    "sleep_session": "sleep",
    "sleep_duration": "sleep",
    "respiratory_rate": "sleep",
    "steps": "daily_activity",
}
_FIELDS = {
    "heart_rate": "timestamp,source,bpm",
    "sleep_session": "id,type,bedtime_start,bedtime_end",
    "sleep_duration": "id,type,bedtime_start,bedtime_end,total_sleep_duration",
    "respiratory_rate": "id,type,bedtime_start,bedtime_end,average_breath",
    "steps": "id,day,timestamp,steps",
}
_DAY = timedelta(days=1)


def oura_scopes(scope: tuple[str, ...]) -> tuple[str, ...]:
    """Request account identity and only the collection permissions in the grant."""
    if not scope or not set(scope).issubset(OURA_TYPES):
        raise ConnectorRefused("unsupported Oura scope")
    groups = {"heartrate" if key == "heart_rate" else "daily" for key in scope}
    return tuple(sorted(groups | {"personal"}))


def _instant(value: str) -> datetime:
    """Reject local civil times without a physical offset."""
    if not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
        r"(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})",
        value,
    ):
        raise ConnectorRefused("invalid Oura timestamp")
    return datetime.fromisoformat(value).astimezone(UTC)


def _utc(moment: datetime) -> str:
    return moment.isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class _Window:
    start: datetime
    end: datetime
    horizon: datetime
    index: int = 0
    token: str = ""
    page: int = 0

    def query(self, kind: str, keys: tuple[str, ...]) -> dict[str, str]:
        """Include adjacent local dates for offsets and naps assigned to tomorrow."""
        if kind == "heartrate":
            params = {"start_datetime": _utc(self.start), "end_datetime": _utc(self.end)}
        else:
            params = {
                "start_date": (self.start.date() - _DAY).isoformat(),
                "end_date": (self.end.date() + 2 * _DAY).isoformat(),
            }
        fields = {field for key in keys for field in _FIELDS[key].split(",")}
        params["fields"] = ",".join(sorted(fields))
        if self.token:
            params["next_token"] = self.token
        return params


def _sleep_value(key: str, point: dict[str, Any], seconds: float) -> float | None:
    """Keep elapsed time, reported time asleep and breaths per minute distinct."""
    if key == "sleep_session":
        return seconds
    elif key == "sleep_duration":
        duration = point["total_sleep_duration"]
        if duration is None:
            return None
        if type(duration) is not int or duration > seconds:
            raise ConnectorRefused("invalid Oura sleep duration")
        return duration / 3600
    else:
        breath = point["average_breath"]
        if breath is None:
            return None
        if isinstance(breath, bool) or not isinstance(breath, (float, int)):
            raise ConnectorRefused("invalid Oura breathing rate")
        return float(breath)


def _sleep(
    key: str, point: dict[str, Any], window: _Window, grant: datetime
) -> tuple[datetime, str | None, float] | None:
    """Select completed intervals wholly within permission by their end time."""
    if point["type"] not in ("sleep", "long_sleep", "late_nap"):
        return None
    start = _instant(point["bedtime_start"])
    end = _instant(point["bedtime_end"])
    if end <= start or end - start > MAX_INTERVAL:
        raise ConnectorRefused("invalid Oura sleep interval")
    if start < grant or not window.start <= end < window.end:
        return None
    value = _sleep_value(key, point, (end - start).total_seconds())
    if value is None:
        return None
    return start, _utc(end) if key == "sleep_session" else None, value


def _identity(kind: str, point: dict[str, Any], start: datetime) -> str:
    """Use document IDs for daily data and source plus instant for pulse."""
    if kind == "heartrate":
        source = point["source"]
        if source not in ("awake", "workout", "rest", "sleep", "live", "session"):
            raise ConnectorRefused("invalid Oura heart rate source")
        identity = f"{source}/{_utc(start)}"
    else:
        identity = point["id"]
        if not isinstance(identity, str) or not re.fullmatch(r"[^\s/]{1,200}", identity):
            raise ConnectorRefused("invalid Oura document identifier")
    return f"{kind}/{identity}"


def _reading(
    key: str, point: dict[str, Any], window: _Window, grant: datetime
) -> ImportRecord | None:
    """Select by physical instant or sleep end and reject pre-grant sleep starts."""
    kind = OURA_TYPES[key]
    ended = None
    if kind == "sleep":
        sleep = _sleep(key, point, window, grant)
        if sleep is None:
            return None
        start, ended, value = sleep
    else:
        start = _instant(point["timestamp"])
        if not window.start <= start < window.end:
            return None
        if key == "steps":
            # A daily total can include activity before the document timestamp.
            # Do not assign the whole day to a grant that began partway through.
            offset = datetime.fromisoformat(point["timestamp"]).tzinfo
            day_start = datetime.combine(date.fromisoformat(point["day"]), time.min, offset)
            if day_start < grant or day_start > start:
                return None
        count = point["bpm" if kind == "heartrate" else "steps"]
        if type(count) is not int:
            raise ConnectorRefused("invalid Oura count")
        value = float(count)
    entry = OBSERVATION_TYPES[key]
    if entry.minimum is not None and not value >= entry.minimum:
        return None
    if entry.maximum is not None and value > entry.maximum:
        return None
    return ImportRecord(key, _identity(kind, point, start), _utc(start), value, ended)


class OuraAdapter:
    """Read one bounded Oura v2 collection page at a time."""

    provider: str = "oura"

    def __init__(
        self, client: httpx.Client, scope: tuple[str, ...], start: datetime, end: datetime
    ) -> None:
        """Freeze the granted types and scan bounds.

        Parameters
        ----------
        client : httpx.Client
            Caller-owned client based at https://api.ouraring.com/.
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
        oura_scopes(scope)
        if start.utcoffset() is None or end.utcoffset() is None:
            raise ConnectorRefused("Oura window requires timezone offsets")
        self._start = start.astimezone(UTC)
        self._end = end.astimezone(UTC)
        if self._start >= self._end:
            raise ConnectorRefused("empty Oura window")
        self._client = client
        self._keys = tuple(sorted(set(scope)))
        self._types = tuple(dict.fromkeys(OURA_TYPES[key] for key in self._keys))
        self._scope = ",".join(self._keys)

    def _chunk(self, start: datetime, horizon: datetime) -> _Window:
        span = _DAY if "heartrate" in self._types else 14 * _DAY
        return _Window(start, start + min(span, horizon - start), horizon)

    def _encode(self, window: _Window) -> str:
        parts = (
            self._scope,
            _utc(window.start),
            _utc(window.horizon),
            str(window.index),
            str(window.page),
            window.token,
        )
        cursor = "|".join(parts)
        if len(cursor) > MAX_CURSOR_CHARS:
            raise ConnectorRefused("oversized Oura continuation")
        return cursor

    def _decode(self, cursor: str) -> _Window:
        try:
            scope, lower, upper, pos, number, token = cursor.split("|", 5)
            start, horizon = _instant(lower), _instant(upper)
            index, page = int(pos), int(number)
            if (
                len(cursor) > MAX_CURSOR_CHARS
                or scope != self._scope
                or not self._start <= start < horizon <= self._end
                or not 0 <= index <= len(self._types)
                or not 0 <= page < 32
                or bool(page) != bool(token)
                or (index == len(self._types) and token)
            ):
                raise ValueError
            return replace(self._chunk(start, horizon), index=index, page=page, token=token)
        except ValueError, OverflowError:
            raise ConnectorRefused("incompatible Oura cursor") from None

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
        window = self._decode(cursor) if cursor else self._chunk(self._start, self._end)
        if window.index == len(self._types):
            if window.end == self._end:
                return SyncPage((), cursor, False)
            # Wrist uploads can arrive late and Oura has no heart-rate webhook.
            # Overlap only a completed scan, never a continuation page.
            window = self._chunk(max(self._start, window.end - _DAY), self._end)
        if str(self._client.base_url) not in (
            "https://api.ouraring.com",
            "https://api.ouraring.com/",
        ):
            raise ConnectorRefused("invalid Oura endpoint")
        kind = self._types[window.index]
        keys = tuple(key for key in self._keys if OURA_TYPES[key] == kind)
        try:
            with self._client.stream(
                "GET",
                f"/v2/usercollection/{kind}",
                params=window.query(kind, keys),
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
                        raise ConnectorRefused("oversized Oura page")
                    payload.extend(chunk)
                return self._page(json.loads(payload), window, keys)
        except httpx.HTTPError, KeyError, TypeError, ValueError, OverflowError, RecursionError:
            raise ConnectorRefused("Oura page refused") from None

    def _page(self, body: dict[str, Any], window: _Window, keys: tuple[str, ...]) -> SyncPage:
        if not isinstance(body, dict) or "error" in body:
            raise ConnectorRefused("invalid Oura page")
        points = body["data"]
        if not isinstance(points, list) or len(points) * len(keys) > MAX_PAGE_RECORDS:
            raise ConnectorRefused("invalid Oura page size")
        token = body.get("next_token")
        if token is None:
            after = replace(window, index=window.index + 1, page=0, token="")
            if after.index == len(self._types) and window.end < window.horizon:
                after = self._chunk(window.end, window.horizon)
        else:
            if not isinstance(token, str) or not token.strip() or token == window.token:
                raise ConnectorRefused("invalid Oura continuation")
            if window.page >= 31:
                raise ConnectorRefused("excessive Oura pagination")
            after = replace(window, token=token, page=window.page + 1)
        rows = tuple(
            record
            for point in points
            for key in keys
            if (record := _reading(key, point, window, self._start)) is not None
        )
        skipped = len(points) * len(keys) - len(rows)
        return SyncPage(rows, self._encode(after), after.index < len(self._types), skipped=skipped)
