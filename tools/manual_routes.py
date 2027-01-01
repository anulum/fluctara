# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Check the routes named by the Markdown and reStructuredText manuals
"""Compare the manuals with the mounted API, including operations outside OpenAPI.

An HTTP verb names an operation. A standalone API path may also name a whole family
of routes. Short names in tables and examples inherit an API prefix from their page.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from itertools import product
from typing import TYPE_CHECKING

from fluctara.api.v1.surface_ledger import ANY_METHOD, WEBSOCKET_METHOD

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator
    from pathlib import Path

    from fluctara.api.v1.surface_ledger import RouteOperation


_PATH = re.compile(
    r"(?<![\w./<])(?:(?P<scheme>https?|wss?)://(?P<host>[^/\s\x60]+))?"
    r"(?P<path>/(?:[\w./~-]|\{[\w,:.-]*\}|\[\w+\])*)"
)
_LOCAL = re.compile(r"(?:api\.fluctara\.com|localhost|127\.0\.0\.1|\[::1\]|host)(?::\w+)?")
_METHOD = re.compile(r"\b(?:GET|POST|PUT|DELETE|PATCH|HEAD|OPTIONS|WS)\b")
_VERBS = re.compile(
    rf"({_METHOD.pattern}(?:[,\s/\x60]+(?:(?:and|or)\s+\x60*)?{_METHOD.pattern})*)"
    r"[-\s*…\x60|('\"]*(?:(?:to|on|from|path|endpoint)\s+\x60*)?$"
)
_CALL = re.compile(r"\.(get|post|put|delete|patch|head|options)\(\s*f?['\"]$")
_PARAMETER = re.compile(r"\{[\w:.-]+\}|\[\w+\]")
_CHOICES = re.compile(r"\{([\w.-]+(?:,[\w.-]+)+)\}")


def _shape(path: str) -> str:
    """Give named parameters and bracketed example values the same segment syntax."""
    return _PARAMETER.sub("{}", path.rstrip("/")) or "/"


class _Operations:
    """Index concrete HTTP and socket operations once for the whole documentation tree."""

    def __init__(self, routes: Iterable[RouteOperation]) -> None:
        """Separate callable paths from prefixes and catch-all mounts."""
        self.methods: dict[str, set[str]] = defaultdict(set)
        self.families: set[str] = set()
        self.templates: dict[int, list[tuple[re.Pattern[str], str]]] = defaultdict(list)
        for route in routes:
            if route.method != ANY_METHOD:
                self.methods[_shape(route.path)].add(route.method)
        for path in self.methods:
            parts = path.split("/")
            self.families.update("/".join(parts[:end]) for end in range(2, len(parts)))
            if "{}" in path:
                pattern = re.escape(path).replace(r"\{\}", "[^/]+")
                self.templates[len(parts)].append((re.compile(pattern), path))

    def matching(self, path: str) -> set[str]:
        """Match declared templates and concrete examples without crossing a slash."""
        if path in self.methods:
            return self.methods[path]
        return {
            method
            for pattern, template in self.templates[path.count("/") + 1]
            if pattern.fullmatch(path)
            for method in self.methods[template]
        }


@dataclass(frozen=True)
class _Mention:
    """A named path and the information needed to resolve its shorthand."""

    line: int
    method: str
    path: str
    retired: bool
    prefix: str
    parent: str
    elided: bool


def _methods(before: str, previous: str, scheme: str) -> list[str]:
    """Read inline requests, table cells, client calls and command-line examples."""
    hit = _VERBS.search(before)
    if not hit and re.fullmatch(r"\s*-?\s*\x60*", before):
        hit = _VERBS.search(previous)
    if hit:
        return _METHOD.findall(hit[1])
    if client := _CALL.search(before):
        return [client[1].upper()]
    if scheme.startswith("ws"):
        return [WEBSOCKET_METHOD]
    if re.search(r"\bcurl\s", before):
        if explicit := re.search(r"(?:-X\s*|--request[ =]+)([A-Z]+)\b", before):
            return [explicit[1]]
        return ["POST" if re.search(r"\s(?:-d|--data|--json)\b", before) else "GET"]
    return []


def _paths(path: str) -> list[str]:
    """Expand a written list of alternatives, keeping a single parameter intact."""
    choices = _CHOICES.search(path)
    if choices:
        return [
            route
            for option in choices[1].split(",")
            for route in _paths(path[: choices.start()] + option + path[choices.end() :])
        ]
    return [path]


def _local_targets(line: str) -> Iterator[re.Match[str]]:
    """Keep relative paths and URLs on the service or its documented local hosts."""
    for match in _PATH.finditer(line):
        if not match["host"] or _LOCAL.fullmatch(match["host"]):
            yield match


def _mentions(page: Path) -> Iterator[_Mention]:
    """Read both page formats and preserve line numbers across RST list tables."""
    number = 0
    declared = ""
    new_section = False
    content = page.read_text(encoding="utf-8")
    api_page = "/api/" in content
    for paragraph in content.split("\n\n"):
        removed = paragraph.startswith("The routes ") and "were removed" in paragraph
        if paragraph.startswith("## ") or re.search(r"\n-{3,}\n?$", paragraph):
            new_section = True
        previous = ""
        for line in paragraph.split("\n"):
            number += 1
            last = ""
            for match in _local_targets(line):
                before = line[: match.start()]
                methods = _methods(before, previous, match["scheme"] or "")
                path = match["path"].rstrip(".")
                short = (
                    last
                    and not methods
                    and re.search(r"/[^\s\x60]*\x60+,? (?:and |or )?\x60+$", before)
                )
                # Frontend page names can also be quoted. Only a route label or the first
                # cell of an API table establishes an unqualified name on its own.
                literal = (
                    api_page
                    and before.endswith("\x60")
                    and line[match.end() :].startswith("\x60")
                    and (
                        re.fullmatch(r"\s*(?:\||\*\s+-)\s*\x60+", before)
                        or re.search(r"\b(?:endpoint|route|request|path)[:\s*]+\x60+$", before)
                    )
                )
                if not (
                    methods
                    or literal
                    or match["scheme"]
                    or removed
                    or short
                    or path.startswith(("/api/", "/ws/"))
                ):
                    continue
                parent = last.rpartition("/")[0] if short else ""
                gone = removed or bool(
                    re.search(r"\bformer[\s\x60]*(?:[A-Z]+\s+)?$", before)
                    or re.match(r"[\x60)\s—-]*retired\b", line[match.end() :])
                )
                if new_section and path.startswith(("/api/", "/ws/")):
                    declared = ""
                    new_section = False
                if re.search(r"\bPrefix[:*\s\x60]*$", before):
                    declared = _shape(path)
                last = path if methods else last
                for option, method in product(_paths(path), methods or [""]):
                    yield _Mention(
                        number, method, option, gone, declared, parent, before.endswith("…")
                    )
            previous = line
        number += 1


def _parents(path: str) -> Iterator[str]:
    """Return API families explicitly named in full or before an elided suffix."""
    parts = path.split("/")
    for end in range(4, len(parts)):
        yield "/".join(parts[:end])


def manual_route_findings(pages: Iterable[Path], routes: Iterable[RouteOperation]) -> list[str]:
    """Report missing operations and routes that the manuals still call retired.

    An explicit prefix binds a section. An absolute path is never resolved
    under another API version. A static mount cannot establish an HTTP method.

    Parameters
    ----------
    pages : iterable of pathlib.Path
        Markdown or reStructuredText files to check. An unreadable file raises OSError.
    routes : iterable of RouteOperation
        Operations returned by the application after materialising its routers.

    Returns
    -------
    list of str
        One diagnostic per mismatch, including the source path, line and operation.
    """
    registered = _Operations(routes)
    findings = []
    for page in pages:
        mentions = list(_mentions(page))
        named = {_shape(hit.path) for hit in mentions if hit.path.startswith("/api/")}
        ancestors = {p for route in named for p in _parents(route)}
        # Some guides introduce their base after the first short example.
        prefixes = (named | {p.rpartition("/")[0] for p in named}) & registered.families
        for mention in mentions:
            path = _shape(mention.path)
            method = mention.method
            if path.startswith(("/api/", "/ws/")):
                if not method and (
                    path in registered.families
                    or (mention.path.endswith("/{}") and path[:-3] in registered.families)
                ):
                    found = True
                else:
                    if not method and path.startswith("/ws/"):
                        method = WEBSOCKET_METHOD
                    allowed = registered.matching(path)
                    found = method in allowed if method else bool(allowed)
            else:
                bases = {mention.prefix} if mention.prefix else prefixes | {""}
                if mention.elided:
                    bases.update(ancestors)
                if mention.parent.startswith("/api/"):
                    bases = {_shape(mention.parent), *_parents(_shape(mention.parent))}
                elif mention.parent:
                    bases.update({_shape(origin + mention.parent) for origin in bases})
                found = any(
                    method in allowed if method else bool(allowed)
                    for base in bases
                    for allowed in (registered.methods.get(_shape(base + path), set()),)
                )
            if found == mention.retired:
                reason = "still registered" if found else "no matching route"
                name = f"{method} {mention.path}".strip()
                findings.append(f"{page}:{mention.line}: {name} ({reason})")
    return findings
