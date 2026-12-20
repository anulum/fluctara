# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — API Surface Ledger
"""Account for every mounted route: who consumes it and what happens to it next.

Every capability is moving into ``fluctara-app``; a route can only be retired once
nothing depends on it. This module holds the vocabulary and the checks. The records
themselves live in :mod:`fluctara.api.v1.surface_ledger_records`.

Use by the app is never written by hand. It is derived from the app's own snapshot of
the operations it sends (``app_api_consumption.json``, copied from
``fluctara-app/config/api-consumption.json``), and use by the public website is derived
from the site's HTML in this repository. Both sources may over-state use; the matching
here preserves that: a route counts as reached when *some* request the source could send
would be routed to it.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

from starlette.routing import Mount, Route, WebSocketRoute

APP_CONSUMPTION_PATH = Path(__file__).with_name("app_api_consumption.json")
"""Committed copy of the app's consumption snapshot."""

APP_CONSUMPTION_SOURCE_COMMIT = "62712f1e509f1eac7075de926eb05d0fac4707c6"
"""``fluctara-app`` commit the copy was taken from."""

WEBSITE_API_ORIGIN = "https://api.fluctara.com"
"""Origin the public website addresses when it calls the server."""

ANY_METHOD = "ANY"
"""Snapshot method meaning every HTTP method and a WebSocket upgrade."""

WEBSOCKET_METHOD = "WS"
"""Method name used for a WebSocket upgrade."""

_HTTP_METHODS = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"})
_UNKNOWN = "{}"


class SurfaceDisposition(StrEnum):
    """What happens next to one route registration."""

    IN_APP = "in_app"
    SERVER_ONLY = "server_only"
    PORT = "port"
    FINISH_THEN_PORT = "finish_then_port"
    RETIRE = "retire"
    OWNER_DECISION = "owner_decision"
    TRIAGE_PENDING = "triage_pending"


class ProductArea(StrEnum):
    """Product area a registration belongs to, aligned with the app catalogue."""

    PRACTICE = "practice"
    WELLNESS = "wellness"
    INSIGHT = "insight"
    DEVICES = "devices"
    COMMUNITY = "community"
    IMMERSIVE = "immersive"
    RESEARCH_AND_CLINIC = "research_and_clinic"
    BUSINESS_AND_PLATFORM = "business_and_platform"
    ACCOUNT_AND_COMMERCE = "account_and_commerce"
    PLATFORM = "platform"


class SurfaceConsumer(StrEnum):
    """Who, other than the app, depends on a route."""

    WEBSITE = "website"
    MAIL_LINK = "mail_link"
    PAYMENT_PROVIDER = "payment_provider"
    OPERATOR = "operator"
    PLATFORM_PROBE = "platform_probe"
    DEVELOPMENT = "development"


@dataclass(frozen=True, slots=True)
class RouteOperation:
    """One method on one mounted path; ``WS`` for a WebSocket route."""

    method: str
    path: str


@dataclass(frozen=True, slots=True)
class ConsumedOperation:
    """One operation a client sends; ``{}`` marks characters not known statically."""

    method: str
    path: str


@dataclass(frozen=True, slots=True)
class RegistrationRecord:
    """Ledger entry for one lazy router registration."""

    module: str
    attribute: str
    area: ProductArea
    disposition: SurfaceDisposition
    consumers: frozenset[SurfaceConsumer] = frozenset()
    reason: str = ""

    @property
    def selector(self) -> tuple[str, str]:
        """Return the registry selector ``(module, attribute)``."""
        return self.module, self.attribute


@dataclass(frozen=True, slots=True)
class ServerRouteRecord:
    """Ledger entry for a route the server mounts outside the registry.

    ``conditional`` marks a route that exists only under some configuration, such as
    metrics or the development schema pages.
    """

    path: str
    area: ProductArea
    disposition: SurfaceDisposition
    consumers: frozenset[SurfaceConsumer] = frozenset()
    reason: str = ""
    conditional: bool = False


_REASON_REQUIRED = frozenset(
    {
        SurfaceDisposition.SERVER_ONLY,
        SurfaceDisposition.PORT,
        SurfaceDisposition.FINISH_THEN_PORT,
        SurfaceDisposition.RETIRE,
        SurfaceDisposition.OWNER_DECISION,
    }
)


# ─── Consumption sources ─────────────────────────────────────────────


def parse_consumption_snapshot(text: str) -> tuple[ConsumedOperation, ...]:
    """Parse the app's consumption snapshot, rejecting anything outside its contract.

    Parameters
    ----------
    text : str
        Input text to parse.

    Returns
    -------
    tuple[ConsumedOperation, ...]
        Consumption records parsed from the snapshot.

    Raises
    ------
    ValueError
        If the document is not schema 1, an operation has an unknown method, or a path
        does not start with ``/api/`` or ``/ws/``.
    """
    document = json.loads(text)
    if not isinstance(document, dict) or document.get("schema") != 1:
        raise ValueError("consumption snapshot must be a schema 1 object")
    entries = document.get("operations")
    if not isinstance(entries, list):
        raise ValueError("consumption snapshot has no operations list")
    operations: list[ConsumedOperation] = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("consumption operation must be an object")
        method, path = entry.get("method"), entry.get("path")
        if method not in _HTTP_METHODS | {ANY_METHOD, WEBSOCKET_METHOD}:
            raise ValueError(f"consumption operation has an unknown method: {method!r}")
        if not isinstance(path, str) or not path.startswith(("/api/", "/ws/")):
            raise ValueError(f"consumption operation has a path outside the API: {path!r}")
        operations.append(ConsumedOperation(str(method), path))
    return tuple(operations)


def load_app_consumption(path: Path = APP_CONSUMPTION_PATH) -> tuple[ConsumedOperation, ...]:
    """Load the committed copy of the app's consumption snapshot."""
    return parse_consumption_snapshot(path.read_text(encoding="utf-8"))


_FORM = re.compile(r"<form\b[^>]*>", re.IGNORECASE)
_HREF = re.compile(r"\bhref\s*=\s*[\"']([^\"']+)[\"']", re.IGNORECASE)
_ACTION = re.compile(r"\baction\s*=\s*[\"']([^\"']+)[\"']", re.IGNORECASE)
_FORM_METHOD = re.compile(r"\bmethod\s*=\s*[\"']([A-Za-z]+)[\"']", re.IGNORECASE)


def _api_path(url: str) -> str | None:
    if not url.startswith(WEBSITE_API_ORIGIN + "/"):
        return None
    path = url[len(WEBSITE_API_ORIGIN) :].split("?", 1)[0].split("#", 1)[0]
    return path if path.startswith(("/api/", "/ws/")) else None


def website_operations(html: str) -> tuple[ConsumedOperation, ...]:
    """Return the server operations one website page sends: form actions and links."""
    operations: set[ConsumedOperation] = set()
    for form in _FORM.findall(html):
        action = _ACTION.search(form)
        path = _api_path(action.group(1)) if action else None
        if path is not None:
            method = _FORM_METHOD.search(form)
            operations.add(ConsumedOperation(method.group(1).upper() if method else "GET", path))
    for url in _HREF.findall(html):
        path = _api_path(url)
        if path is not None:
            operations.add(ConsumedOperation("GET", path))
    return tuple(sorted(operations, key=lambda item: (item.path, item.method)))


def load_website_consumption(site_root: Path) -> tuple[ConsumedOperation, ...]:
    """Collect the operations every HTML page of the public website sends."""
    operations: set[ConsumedOperation] = set()
    for page in sorted(site_root.rglob("*.html")):
        operations.update(website_operations(page.read_text(encoding="utf-8")))
    return tuple(sorted(operations, key=lambda item: (item.path, item.method)))


# ─── Mounted routes ──────────────────────────────────────────────────


def _operations_of(route: object, prefix: str) -> Iterator[RouteOperation]:
    if isinstance(route, WebSocketRoute):
        yield RouteOperation(WEBSOCKET_METHOD, prefix + route.path)
        return
    if isinstance(route, Route):
        for method in sorted(route.methods or ()):
            yield RouteOperation(method, prefix + route.path)
        return
    if isinstance(route, Mount):
        yield RouteOperation(ANY_METHOD, prefix + route.path + "/{path:path}")
        return
    original = getattr(route, "original_router", None)
    context = getattr(route, "include_context", None)
    if original is None or context is None:
        raise TypeError(f"unsupported route type: {type(route).__name__}")
    yield from _router_operations(original, prefix + context.prefix)


def _router_operations(router: Any, prefix: str) -> Iterator[RouteOperation]:
    # A route's path already carries its own router's prefix, and an include context's
    # prefix already carries the including router's prefix, so only outer includes add up.
    for child in router.routes:
        yield from _operations_of(child, prefix)


def router_operations(router: Any) -> tuple[RouteOperation, ...]:
    """Flatten a router's routes, included routers and mounts into sorted operations.

    ``router`` is an ``APIRouter`` or an application's ``router``.

    Parameters
    ----------
    router : Any
        API router whose operations are inspected.

    Returns
    -------
    tuple[RouteOperation, ...]
        Operations exposed by the supplied router.

    Notes
    -----
    ``TypeError`` — If a route is of a kind the ledger cannot account for.
    """
    found = set(_router_operations(router, ""))
    return tuple(sorted(found, key=lambda item: (item.path, item.method)))


def is_included_router(route: object) -> bool:
    """Return whether a mounted route is an included-router proxy."""
    return getattr(route, "original_router", None) is not None


def shadowed_operations(
    registered: Mapping[tuple[str, str], Iterable[RouteOperation]],
) -> dict[RouteOperation, tuple[tuple[str, str], ...]]:
    """Return operations mounted by more than one registration; only the first is served."""
    owners: dict[RouteOperation, list[tuple[str, str]]] = {}
    for selector, operations in registered.items():
        for operation in set(operations):
            owners.setdefault(operation, []).append(selector)
    return {
        operation: tuple(selectors) for operation, selectors in owners.items() if len(selectors) > 1
    }


# ─── Path pattern intersection ───────────────────────────────────────

_LITERAL, _ANYTHING, _SEGMENT, _ONE_OR_MORE = range(4)
_ROUTE_PARAMETER = re.compile(r"\{[^}:]+(?::([a-z]+))?\}")
_OTHER = "\0"


def _consumed_tokens(path: str) -> list[tuple[int, str]]:
    tokens: list[tuple[int, str]] = []
    for index, part in enumerate(path.split(_UNKNOWN)):
        if index:
            tokens.append((_ANYTHING, ""))
        tokens.extend((_LITERAL, character) for character in part)
    return tokens


def _route_tokens(path: str) -> list[tuple[int, str]]:
    tokens: list[tuple[int, str]] = []
    position = 0
    for match in _ROUTE_PARAMETER.finditer(path):
        tokens.extend((_LITERAL, character) for character in path[position : match.start()])
        tokens.append((_ONE_OR_MORE if match.group(1) == "path" else _SEGMENT, ""))
        position = match.end()
    tokens.extend((_LITERAL, character) for character in path[position:])
    return tokens


def _closure(tokens: list[tuple[int, str]], states: set[tuple[int, bool]]) -> set[tuple[int, bool]]:
    """Add the states reachable without consuming a character.

    A state ``(index, inside)`` sits before token ``index``; ``inside`` records that a
    one-or-more wildcard at ``index`` has consumed at least one character.
    """
    pending = list(states)
    closed = set(states)
    while pending:
        index, inside = pending.pop()
        if index >= len(tokens):
            continue
        kind = tokens[index][0]
        if kind == _ANYTHING or (kind in (_SEGMENT, _ONE_OR_MORE) and inside):
            step = (index + 1, False)
            if step not in closed:
                closed.add(step)
                pending.append(step)
    return closed


def _advance(
    tokens: list[tuple[int, str]], states: set[tuple[int, bool]], character: str
) -> set[tuple[int, bool]]:
    moved: set[tuple[int, bool]] = set()
    for index, _inside in states:
        if index >= len(tokens):
            continue
        kind, literal = tokens[index]
        if kind == _LITERAL:
            if literal == character:
                moved.add((index + 1, False))
        elif kind == _ANYTHING:
            moved.add((index, False))
        elif kind == _ONE_OR_MORE or character != "/":
            moved.add((index, True))
    return _closure(tokens, moved)


def paths_can_coincide(consumed: str, route: str) -> bool:
    """Return whether some concrete path matches both a consumed and a route pattern.

    ``{}`` in ``consumed`` stands for any characters, possibly none. In ``route``,
    ``{name}`` is one non-empty segment and ``{name:path}`` one or more characters.
    """
    left, right = _consumed_tokens(consumed), _route_tokens(route)
    alphabet = {literal for kind, literal in left + right if kind == _LITERAL} | {_OTHER}
    start = (frozenset(_closure(left, {(0, False)})), frozenset(_closure(right, {(0, False)})))
    seen = {start}
    pending = [start]
    while pending:
        left_states, right_states = pending.pop()
        if any(index == len(left) for index, _ in left_states) and any(
            index == len(right) for index, _ in right_states
        ):
            return True
        for character in alphabet:
            step = (
                frozenset(_advance(left, set(left_states), character)),
                frozenset(_advance(right, set(right_states), character)),
            )
            if step[0] and step[1] and step not in seen:
                seen.add(step)
                pending.append(step)
    return False


def reaches(consumed: ConsumedOperation, route: RouteOperation) -> bool:
    """Return whether a consumed operation could be routed to a mounted operation.

    A trailing-slash difference still reaches the route, because the server redirects it.
    """
    if consumed.method not in (ANY_METHOD, route.method) and route.method != ANY_METHOD:
        return False
    candidates = {consumed.path, consumed.path.rstrip("/") or "/", consumed.path + "/"}
    return any(paths_can_coincide(candidate, route.path) for candidate in candidates)


def _literal_prefix(pattern: str) -> str:
    cut = [index for index in (pattern.find(_UNKNOWN), pattern.find("{")) if index >= 0]
    return (pattern[: min(cut)] if cut else pattern).rstrip("/")


def reached_operations(
    consumed: Iterable[ConsumedOperation], operations: Iterable[RouteOperation]
) -> dict[ConsumedOperation, frozenset[RouteOperation]]:
    """Map every consumed operation to the mounted operations it could reach."""
    routes = tuple((route, _literal_prefix(route.path)) for route in operations)
    result: dict[ConsumedOperation, frozenset[RouteOperation]] = {}
    for item in consumed:
        prefix = _literal_prefix(item.path)
        result[item] = frozenset(
            route
            for route, route_prefix in routes
            # Two patterns can only coincide when one literal prefix extends the other.
            if prefix[: len(route_prefix)] == route_prefix[: len(prefix)] and reaches(item, route)
        )
    return result


# ─── Validation ──────────────────────────────────────────────────────


def validate_records(
    registrations: Iterable[RegistrationRecord], server_routes: Iterable[ServerRouteRecord]
) -> tuple[str, ...]:
    """Return findings for malformed, duplicated or unexplained records."""
    findings: list[str] = []
    seen: set[tuple[str, str]] = set()
    for record in registrations:
        if record.selector in seen:
            findings.append(f"duplicate registration record: {record.selector!r}")
        seen.add(record.selector)
        findings.extend(
            _record_findings(
                repr(record.selector), record.disposition, record.consumers, record.reason
            )
        )
    paths: set[str] = set()
    for route in server_routes:
        if route.path in paths:
            findings.append(f"duplicate server route record: {route.path!r}")
        paths.add(route.path)
        findings.extend(
            _record_findings(repr(route.path), route.disposition, route.consumers, route.reason)
        )
    return tuple(findings)


def _record_findings(
    name: str,
    disposition: SurfaceDisposition,
    consumers: frozenset[SurfaceConsumer],
    reason: str,
) -> list[str]:
    findings: list[str] = []
    if disposition in _REASON_REQUIRED and not reason.strip():
        findings.append(f"{name}: {disposition.value} needs a reason")
    if disposition is SurfaceDisposition.SERVER_ONLY and not consumers:
        findings.append(f"{name}: server_only needs at least one consumer")
    return findings


def registration_findings(
    records: Mapping[tuple[str, str], RegistrationRecord],
    registered: Mapping[tuple[str, str], tuple[RouteOperation, ...]],
    app_reached: Iterable[RouteOperation],
    website_reached: Iterable[RouteOperation],
) -> tuple[str, ...]:
    """Check registration records against the registry and both consumers.

    Every registration needs exactly one record; ``in_app`` must hold exactly for the
    registrations the app reaches; a registration the website reaches must name the
    website as a consumer.
    """
    findings: list[str] = []
    for selector in sorted(set(registered) - set(records)):
        findings.append(f"registration has no ledger record: {selector!r}")
    for selector in sorted(set(records) - set(registered)):
        findings.append(f"ledger record names no registration: {selector!r}")
    app_set, website_set = set(app_reached), set(website_reached)
    for selector in sorted(set(records) & set(registered)):
        record, operations = records[selector], set(registered[selector])
        used_by_app = bool(operations & app_set)
        if used_by_app and record.disposition is not SurfaceDisposition.IN_APP:
            findings.append(
                f"{selector!r}: the app reaches it but the record says {record.disposition.value}"
            )
        if not used_by_app and record.disposition is SurfaceDisposition.IN_APP:
            findings.append(
                f"{selector!r}: recorded in_app but the app reaches none of its operations"
            )
        if operations & website_set and SurfaceConsumer.WEBSITE not in record.consumers:
            findings.append(
                f"{selector!r}: the website reaches it but the record does not name the website"
            )
    return tuple(findings)


def server_route_findings(
    records: Iterable[ServerRouteRecord], operations: Iterable[RouteOperation]
) -> tuple[str, ...]:
    """Check server-level records against the routes mounted outside the registry.

    Every mounted path needs a record; a record that is not conditional must be mounted.
    """
    mounted = {operation.path for operation in operations}
    recorded = {record.path: record for record in records}
    findings = [
        f"server route has no ledger record: {path!r}" for path in sorted(mounted - set(recorded))
    ]
    findings.extend(
        f"ledger server route is not mounted: {path!r}"
        for path, record in sorted(recorded.items())
        if path not in mounted and not record.conditional
    )
    return tuple(findings)


def unreached_consumption(
    reached: Mapping[ConsumedOperation, frozenset[RouteOperation]],
) -> tuple[ConsumedOperation, ...]:
    """Return consumed operations that no mounted route could serve."""
    return tuple(item for item, routes in reached.items() if not routes)


def disposition_counts(records: Iterable[RegistrationRecord]) -> dict[str, int]:
    """Count registration records per disposition."""
    counts = {disposition.value: 0 for disposition in SurfaceDisposition}
    for record in records:
        counts[record.disposition.value] += 1
    return counts
