# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — WHOOP API v2 observations
"""Read WHOOP user collections within a fixed grant and UTC window.

See https://developer.whoop.com/api/. Recovery measures are dated by the
provider's recording time, not the start of a sleep. Sleep performance
is a percentage of sleep need met, distinct from a generic sleep score.
"""

from __future__ import annotations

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

WHOOP_TYPES = {
    "hrv_rmssd": "recovery",
    "resting_hr": "recovery",
    "sleep_session": "sleep",
    "sleep_duration": "sleep",
    "respiratory_rate": "sleep",
    "activity_session": "workout",
}
_PATHS = {
    "recovery": "/developer/v2/recovery",
    "sleep": "/developer/v2/activity/sleep",
    "workout": "/developer/v2/activity/workout",
}
_FIELDS = {
    "hrv_rmssd": "hrv_rmssd_milli",
    "resting_hr": "resting_heart_rate",
    "respiratory_rate": "respiratory_rate",
}
_DAY = timedelta(days=1)
_LIMIT = 25


def whoop_scopes(scope: tuple[str, ...]) -> tuple[str, ...]:
    """Request identity, refresh and only the collections needed for the grant."""
    if not scope or not set(scope).issubset(WHOOP_TYPES):
        raise ConnectorRefused("unsupported WHOOP scope")
    groups = {"read:" + WHOOP_TYPES[key] for key in scope}
    return tuple(sorted(groups | {"offline", "read:profile"}))


def _instant(value: str) -> datetime:
    """Reject local civil times without a physical offset."""
    if not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
        r"(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})",
        value,
    ):
        raise ConnectorRefused("invalid WHOOP timestamp")
    return datetime.fromisoformat(value).astimezone(UTC)


def _utc(moment: datetime) -> str:
    """Format a UTC instant for WHOOP and the tracker."""
    return moment.isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class _Window:
    """Frozen collection bounds and continuation within the original scan."""

    start: datetime
    end: datetime
    horizon: datetime
    index: int = 0
    token: str = ""
    page: int = 0

    def query(self) -> dict[str, str]:
        """Preserve the original time filters when advancing a WHOOP token."""
        params = {"start": _utc(self.start), "end": _utc(self.end), "limit": str(_LIMIT)}
        if self.token:
            params["nextToken"] = self.token
        return params


def _duration(summary: dict[str, Any], seconds: float) -> float:
    """Sum only measured sleep stages and convert milliseconds to hours."""
    total = 0
    for stage in ("light", "slow_wave", "rem"):
        amount = summary[f"total_{stage}_sleep_time_milli"]
        if type(amount) is not int or amount < 0:
            raise ConnectorRefused("invalid WHOOP stage duration")
        total += amount
    if total > round(seconds * 1000):
        raise ConnectorRefused("sleep exceeds WHOOP interval")
    return total / 3_600_000


def _measurement(key: str, point: dict[str, Any], seconds: float) -> float | None:
    """Select only scored values within the tracker's physical bounds."""
    if point["score_state"] != "SCORED":
        return None
    score = point["score"]
    if key == "sleep_duration":
        return _duration(score["stage_summary"], seconds)
    value = score.get(_FIELDS[key])
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConnectorRefused("invalid WHOOP measurement")
    entry = OBSERVATION_TYPES[key]
    if entry.minimum is not None and not value >= entry.minimum:
        return None
    if entry.maximum is not None and value > entry.maximum:
        return None
    return float(value)


def _reading(key: str, point: dict[str, Any], window: _Window) -> ImportRecord | None:
    """Keep recovery recording times separate from physical activity intervals."""
    kind = WHOOP_TYPES[key]
    ended = None
    seconds = 0.0
    if kind == "recovery":
        cycle = point["cycle_id"]
        if type(cycle) is not int or not 1 <= cycle < 2**63:
            raise ConnectorRefused("invalid WHOOP recovery cycle")
        identity = f"recovery/{cycle}"
        start = _instant(point["created_at"])
    else:
        uid = point["id"]
        if not re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", uid):
            raise ConnectorRefused("invalid WHOOP activity identifier")
        identity = f"{kind}/{uid.lower()}"
        start, end = _instant(point["start"]), _instant(point["end"])
        if end <= start or end - start > MAX_INTERVAL:
            raise ConnectorRefused("invalid WHOOP interval")
        if end > window.horizon:
            return None
        ended = _utc(end)
        seconds = (end - start).total_seconds()
    if not window.start <= start < window.end:
        return None
    if key in ("sleep_session", "activity_session"):
        return ImportRecord(key, identity, _utc(start), seconds, ended)
    value = _measurement(key, point, seconds)
    if value is None:
        return None
    return ImportRecord(key, identity, _utc(start), value)


class WhoopAdapter:
    """Read one bounded WHOOP v2 collection page at a time."""

    provider: str = "whoop"

    def __init__(
        self,
        client: httpx.Client,
        scope: tuple[str, ...],
        start: datetime,
        end: datetime,
        *,
        identity: str,
    ) -> None:
        """Freeze the granted types and scan bounds.

        Parameters
        ----------
        client : httpx.Client
            Caller-owned client based at https://api.prod.whoop.com/.
        scope : tuple[str, ...]
            Tracker types from the active consent.
        start : datetime
            Inclusive grant boundary with timezone offset.
        end : datetime
            Exclusive scan horizon with timezone offset.
        identity : str
            Decimal user ID verified by the WHOOP basic profile endpoint.

        Raises
        ------
        ConnectorRefused
            If the grant or its time window cannot be used.
        """
        whoop_scopes(scope)
        if not re.fullmatch(r"[1-9][0-9]{0,18}", identity) or int(identity) >= 2**63:
            raise ConnectorRefused("invalid WHOOP account")
        self._identity = identity
        if start.utcoffset() is None or end.utcoffset() is None:
            raise ConnectorRefused("WHOOP window requires timezone offsets")
        self._start = start.astimezone(UTC)
        self._end = end.astimezone(UTC)
        if self._start >= self._end:
            raise ConnectorRefused("empty WHOOP window")
        self._client = client
        self._keys = tuple(sorted(set(scope)))
        self._types = tuple(sorted({WHOOP_TYPES[key] for key in self._keys}))
        self._scope = identity + ":" + ",".join(self._keys)

    def _chunk(self, start: datetime, horizon: datetime) -> _Window:
        """Finish each collection before moving to another fortnight."""
        span = 14 * _DAY
        return _Window(start, start + min(span, horizon - start), horizon)

    def _encode(self, window: _Window) -> str:
        """Bind the bounded continuation to one account and consent scope."""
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
            raise ConnectorRefused("oversized WHOOP continuation")
        return cursor

    def _decode(self, cursor: str) -> _Window:
        """Refuse incompatible grants, horizons and page states before HTTP."""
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
            raise ConnectorRefused("incompatible WHOOP cursor") from None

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
            window = self._chunk(max(self._start, window.end - _DAY), self._end)
        if str(self._client.base_url) not in (
            "https://api.prod.whoop.com",
            "https://api.prod.whoop.com/",
        ):
            raise ConnectorRefused("invalid WHOOP endpoint")
        kind = self._types[window.index]
        keys = tuple(key for key in self._keys if WHOOP_TYPES[key] == kind)
        try:
            with self._client.stream(
                "GET",
                _PATHS[kind],
                params=window.query(),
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
                        raise ConnectorRefused("oversized WHOOP page")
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
        ):
            raise ConnectorRefused("WHOOP page refused") from None

    def _page(self, body: dict[str, Any], window: _Window, keys: tuple[str, ...]) -> SyncPage:
        """Check ownership for every row before projecting consented types."""
        if not isinstance(body, dict) or "error" in body:
            raise ConnectorRefused("invalid WHOOP page")
        points = body["records"]
        if not isinstance(points, list) or len(points) > min(_LIMIT, MAX_PAGE_RECORDS // len(keys)):
            raise ConnectorRefused("invalid WHOOP page size")
        for point in points:
            owner = point["user_id"]
            if type(owner) is not int or str(owner) != self._identity:
                raise ConnectorRefused("unexpected WHOOP account")
        after = self._advance(window, body.get("next_token"))
        rows = tuple(
            record
            for point in points
            for key in keys
            if (record := _reading(key, point, window)) is not None
        )
        skipped = len(points) * len(keys) - len(rows)
        return SyncPage(rows, self._encode(after), after.index < len(self._types), skipped=skipped)

    def _advance(self, window: _Window, token: object) -> _Window:
        """Follow one bounded token chain before advancing collections or dates."""
        if token is None:
            after = replace(window, index=window.index + 1, page=0, token="")
            if after.index == len(self._types) and window.end < window.horizon:
                return self._chunk(window.end, window.horizon)
            return after
        if not isinstance(token, str) or not token.strip() or token == window.token:
            raise ConnectorRefused("invalid WHOOP continuation")
        if window.page >= 31:
            raise ConnectorRefused("excessive WHOOP pagination")
        return replace(window, token=token, page=window.page + 1)
