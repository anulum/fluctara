# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Google Health v4 observations
"""Read Google Health data points under a fixed consent scope and UTC window.

See https://developers.google.com/health/data-types and
https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints/list
and the companion dataPoints:rollUp method for hourly mean heart rate.
Daily summaries lack a physical instant. Exercise supports only local civil
time filters. Neither can be mapped unambiguously to this UTC window.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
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

GOOGLE_TYPES = {
    "heart_rate": "heart-rate",
    "hrv_rmssd": "heart-rate-variability",
    "respiratory_rate": "respiratory-rate-sleep-summary",
    "body_mass": "weight",
    "steps": "steps",
    "sleep_session": "sleep",
    "sleep_duration": "sleep",
}
_GROUPS = {"steps": "activity_and_fitness", "sleep": "sleep"}
_RMSSD = "rootMeanSquareOfSuccessiveDifferencesMilliseconds"


def google_scopes(scope: tuple[str, ...]) -> tuple[str, ...]:
    """Return only the Google read permissions needed by these tracker types."""
    if not scope or not set(scope).issubset(GOOGLE_TYPES):
        raise ConnectorRefused("unsupported Google Health scope")
    groups = {_GROUPS.get(GOOGLE_TYPES[key], "health_metrics_and_measurements") for key in scope}
    return tuple(
        f"https://www.googleapis.com/auth/googlehealth.{g}.readonly" for g in sorted(groups)
    )


def _instant(value: str) -> datetime:
    """Require physical timestamps with a date, time and explicit offset."""
    if not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
        r"(?:\.[0-9]{1,9})?(?:Z|[+-][0-9]{2}:[0-9]{2})",
        value,
    ):
        raise ConnectorRefused("invalid Google timestamp")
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

    def query(self, kind: str) -> dict[str, str]:
        """Keep filters identical when replaying a page token."""
        field = {
            "sleep": "sleep.interval.end_time",
            "steps": "steps.interval.start_time",
        }.get(kind, kind.replace("-", "_") + ".sample_time.physical_time")
        params = {
            "filter": f'{field} >= "{_utc(self.start)}" AND {field} < "{_utc(self.end)}"',
            "pageSize": "25" if kind == "sleep" else str(MAX_PAGE_RECORDS),
        }
        if self.token:
            params["pageToken"] = self.token
        return params


_HOUR = timedelta(hours=1)


def _hour(moment: datetime) -> datetime:
    return moment.replace(minute=0, second=0, microsecond=0)


class _Outlier(ValueError):
    """A single measurement cannot be stored within the tracker limits."""


def _bounded(key: str, value: float) -> float:
    entry = OBSERVATION_TYPES[key]
    if entry.minimum is not None and not value >= entry.minimum:
        raise _Outlier
    if entry.maximum is not None and value > entry.maximum:
        raise _Outlier
    return value


def _heart(point: dict[str, Any], window: _Window) -> ImportRecord | None:
    """Keep one reconciled mean per complete UTC hour, independent of query or value."""
    start = _instant(point["startTime"])
    end = _instant(point["endTime"])
    if (
        start != _hour(start)
        or end - start != _HOUR
        or not window.start <= start < end <= window.end
    ):
        raise ConnectorRefused("invalid Google rollup interval")
    if "heartRate" not in point:
        return None  # Google omits the union value for an empty hour.
    mean = _bounded("heart_rate", _number(point["heartRate"]["beatsPerMinuteAvg"]))
    return ImportRecord("heart_rate", "heart-rate/hour/" + _utc(start), _utc(start), mean)


def _identity(point: dict[str, Any], kind: str, times: tuple[str, ...]) -> str:
    """Use the resource name, or fingerprint unnamed samples by source and time."""
    name = point.get("name", "")
    if name != "":
        if not re.fullmatch(rf"users/[^/\s]+/dataTypes/{kind}/dataPoints/[^/\s]+", name):
            raise ConnectorRefused("invalid Google resource name")
        return str(name)
    source = point.get("dataSource", {})
    if not isinstance(source, dict):
        raise ConnectorRefused("invalid Google data source")
    material = json.dumps([kind, times, source], sort_keys=True, allow_nan=False)
    return hashlib.sha256(material.encode()).hexdigest()


def _count(value: object) -> int:
    """Google sends int64 counts as decimal strings."""
    if not re.fullmatch("-?[0-9]{1,19}", str(value)):
        raise ConnectorRefused("invalid Google count")
    return int(str(value))


def _number(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (float, int)):
        raise ConnectorRefused("invalid Google measurement")
    return float(value)


def _sample(key: str, data: dict[str, Any]) -> float | None:
    if key == "body_mass":
        return _number(data["weightGrams"]) / 1000
    if key == "respiratory_rate":
        return _number(data["fullSleepStats"]["breathsPerMinute"])
    if _RMSSD not in data and "standardDeviationMilliseconds" in data:
        return None  # SDNN is a different HRV measure.
    return _number(data[_RMSSD])


def _interval(key: str, data: dict[str, Any], seconds: float) -> float | None:
    if key == "steps":
        return _count(data["count"])
    if key == "sleep_session":
        return seconds
    summary = data.get("summary", {})
    if not isinstance(summary, dict):
        raise ConnectorRefused("invalid sleep summary")
    if "minutesAsleep" not in summary:
        return None  # Never substitute time in bed.
    minutes = _count(summary["minutesAsleep"])
    if minutes * 60 > seconds:
        raise _Outlier
    return minutes / 60


def _record(key: str, point: dict[str, Any], window: _Window) -> ImportRecord | None:
    """Validate the provider union and the relevant physical time before import."""
    kind = GOOGLE_TYPES[key]
    first, *rest = kind.split("-")
    field = first + "".join(word.title() for word in rest)
    if not isinstance(point, dict) or field not in point:
        raise ConnectorRefused("unexpected Google data point type")
    data = point[field]
    if not isinstance(data, dict):
        raise ConnectorRefused("invalid Google point")
    times: tuple[str, ...]
    if kind in ("sleep", "steps"):
        interval = data["interval"]
        start = _instant(interval["startTime"])
        end = _instant(interval["endTime"])
        if end <= start or end - start > MAX_INTERVAL:
            raise ConnectorRefused("invalid Google interval")
        anchor = end if kind == "sleep" else start
        times = (_utc(start), _utc(end))
        value = _interval(key, data, (end - start).total_seconds())
    else:
        anchor = _instant(data["sampleTime"]["physicalTime"])
        times = (_utc(anchor),)
        value = _sample(key, data)
    if not window.start <= anchor < window.end:
        raise ConnectorRefused("Google data point outside requested window")
    if value is None:
        return None
    _bounded(key, value)
    ended = times[-1] if key == "sleep_session" else None
    return ImportRecord(key, _identity(point, kind, times), times[0], value, ended)


class GoogleHealthAdapter:
    """Read one page for a consented type at a time.

    Attributes
    ----------
    provider : str
        Registry key for Google Health.
    """

    provider: str = "google_health"

    def __init__(
        self, client: httpx.Client, scope: tuple[str, ...], start: datetime, end: datetime
    ) -> None:
        """Freeze a consented query window.

        Parameters
        ----------
        client : httpx.Client
            Caller-owned client based at https://health.googleapis.com.
        scope : tuple[str, ...]
            Exact tracker types from the active Google Health consent.
        start : datetime
            Offset-aware inclusive start.
        end : datetime
            Offset-aware exclusive end. Retain the lower
            bound and advance the end on subsequent runs. In-flight tokens
            always finish their original window before advancing.

        Raises
        ------
        ConnectorRefused
            The window lacks an offset or has no positive duration.
        """
        google_scopes(scope)
        if start.utcoffset() is None or end.utcoffset() is None:
            raise ConnectorRefused("Google window requires timezone offsets")
        self._start = start.astimezone(UTC)
        self._end = end.astimezone(UTC)
        if self._start >= self._end:
            raise ConnectorRefused("empty Google window")
        self._client = client
        self._keys = tuple(sorted(set(scope)))
        self._types = tuple(dict.fromkeys(GOOGLE_TYPES[key] for key in self._keys))
        self._scope = ",".join(self._keys)

    def _chunk(self, start: datetime, horizon: datetime) -> _Window:
        """Bound heart-rate requests to fourteen days and finish every type per chunk."""
        end = horizon
        if "heart_rate" in self._keys and horizon - _hour(start) > timedelta(days=14):
            end = _hour(start) + timedelta(days=14)
        return _Window(start, end, horizon)

    def _encode(self, window: _Window) -> str:
        times = (_utc(window.start), _utc(window.horizon))
        cursor = "|".join((self._scope, *times, str(window.index), window.token))
        if len(cursor) > MAX_CURSOR_CHARS:
            raise ConnectorRefused("oversized Google continuation")
        return cursor

    def _decode(self, cursor: str) -> _Window:
        scope, lower, upper, pos, token = cursor.split("|", 4)
        start, horizon, index = _instant(lower), _instant(upper), int(pos)
        if (
            scope != self._scope
            or not self._start <= start < horizon <= self._end
            or not 0 <= index <= len(self._types)
            or len(cursor) > MAX_CURSOR_CHARS
        ):
            raise ConnectorRefused("incompatible Google cursor")
        return replace(self._chunk(start, horizon), index=index, token=token)

    def in_progress(self, cursor: str | None) -> bool:
        """Report whether a saved scan still has a page, type or chunk to finish."""
        return cursor is not None and self._decode(cursor).index < len(self._types)

    def replay_cursor(self, since: datetime, cursor: str | None) -> str | None:
        """Restart at the notice or last completed end, never before the grant."""
        if cursor is None:
            return None
        previous = self._decode(cursor)
        if previous.index < len(self._types) or since.utcoffset() is None:
            raise ConnectorRefused("cannot replay an unfinished window or a local time")
        start = max(self._start, min(previous.end, since.astimezone(UTC)))
        return self._encode(self._chunk(start, self._end)) if start < self._end else cursor

    def _resume(self, cursor: str | None) -> _Window:
        if cursor is None:
            return self._chunk(self._start, self._end)
        window = self._decode(cursor)
        if window.index == len(self._types) and window.end < self._end:
            return self._chunk(window.end, self._end)
        return window

    def _rollup(self, window: _Window, headers: dict[str, str]) -> SyncPage:
        first = _hour(self._start)
        if first < self._start:
            first += _HOUR
        start = max(first, _hour(window.start))
        end = _hour(window.end)
        if start >= end:
            return self._page(window, "heart-rate", {})
        params: dict[str, Any] = {
            "range": {"startTime": _utc(start), "endTime": _utc(end)},
            "windowSize": "3600s",
            "pageSize": MAX_PAGE_RECORDS,
        }
        if window.token:
            params["pageToken"] = window.token
        response = self._client.post(
            "/v4/users/me/dataTypes/heart-rate/dataPoints:rollUp",
            json=params,
            headers=headers,
            follow_redirects=False,
        )
        response.raise_for_status()
        return self._page(
            window, "heart-rate", response.json(), replace(window, start=start, end=end)
        )

    def fetch_page(self, access_token: str, cursor: str | None) -> SyncPage:
        """Return validated observations and an opaque cursor safe to persist."""
        try:
            window = self._resume(cursor)
            if window.index == len(self._types):
                return SyncPage((), cursor, False)
            kind = self._types[window.index]
            headers = {"Authorization": f"Bearer {access_token}"}
            if kind == "heart-rate":
                return self._rollup(window, headers)
            response = self._client.get(
                f"/v4/users/me/dataTypes/{kind}/dataPoints",
                params=window.query(kind),
                headers=headers,
                follow_redirects=False,
            )
            response.raise_for_status()
            return self._page(window, kind, response.json())
        except httpx.HTTPError, KeyError, TypeError, ValueError, OverflowError:
            raise ConnectorRefused("Google Health page refused") from None

    def _page(
        self, window: _Window, kind: str, body: dict[str, Any], rollup: _Window | None = None
    ) -> SyncPage:
        if not isinstance(body, dict) or "error" in body:
            raise ConnectorRefused("invalid Google page")
        points = body.get("rollupDataPoints" if rollup else "dataPoints", [])
        token = body.get("nextPageToken", "")
        if not isinstance(points, list) or len(points) > (
            25 if kind == "sleep" else MAX_PAGE_RECORDS
        ):
            raise ConnectorRefused("invalid Google page size")
        if not isinstance(token, str) or (token and window.token == token):
            raise ConnectorRefused("invalid Google continuation")
        index = window.index if token else window.index + 1
        after = replace(window, index=index, token=token)
        if index == len(self._types) and window.end < window.horizon:
            after = self._chunk(window.end, window.horizon)
        rows, skipped = self._rows(points, kind, window, rollup)
        return SyncPage(rows, self._encode(after), after.index < len(self._types), skipped=skipped)

    def _rows(
        self, points: list[dict[str, Any]], kind: str, window: _Window, rollup: _Window | None
    ) -> tuple[tuple[ImportRecord, ...], int]:
        rows = []
        skipped = 0
        keys = [key for key in self._keys if GOOGLE_TYPES[key] == kind]
        for point in points:
            for key in keys:
                try:
                    row = _heart(point, rollup) if rollup else _record(key, point, window)
                except _Outlier:
                    skipped += 1
                    continue
                if row is None:
                    continue
                # Sleep is selected by end time and may have begun before consent.
                if _instant(row.started_at) < self._start:
                    skipped += 1
                else:
                    rows.append(row)
        return tuple(rows), skipped
