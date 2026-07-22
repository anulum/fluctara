# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Frontend Endpoint Parity
"""Guard the SvelteKit frontend /api/v1 contract against backend drift."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.routing import APIRoute

from fluctara.middleware.frontend_compat import _RULES
from fluctara.server import create_app

_FRONTEND_ENDPOINTS = (
    Path(__file__).resolve().parents[2].parent
    / "FLUCTARA.COM"
    / "src"
    / "lib"
    / "api"
    / "endpoints.ts"
)
_HTTP_METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE"}
_CALL_TOKEN = re.compile(r"api\.(get|post|put|patch|delete)\b|fetchBlob\b")


def _replace_template_expressions(path: str) -> str:
    parts: list[str] = []
    i = 0
    while i < len(path):
        if path[i] == "$" and i + 1 < len(path) and path[i + 1] == "{":
            depth = 1
            j = i + 2
            while j < len(path) and depth:
                if path[j] == "{":
                    depth += 1
                elif path[j] == "}":
                    depth -= 1
                j += 1
            expr = path[i + 2 : j - 1]
            parts.append("" if "?" in expr else "{}")
            i = j
            continue
        parts.append(path[i])
        i += 1
    return "".join(parts)


def _normalise_path(path: str) -> str:
    path = _replace_template_expressions(path)
    path = path.split("?", 1)[0]
    path = re.sub(r"\{[^}/]+\}", "{}", path)
    if path != "/":
        path = path.rstrip("/")
    return path or "/"


def _apply_frontend_compat(path: str) -> str:
    rewritten = path
    for pattern, replacement in _RULES:
        candidate = pattern.sub(replacement, rewritten)
        if candidate != rewritten:
            rewritten = candidate
            break
    return _normalise_path(rewritten)


def _consume_string_literal(text: str, start: int) -> tuple[str, int]:
    quote = text[start]
    i = start + 1
    parts: list[str] = []

    while i < len(text):
        ch = text[i]
        if ch == "\\" and i + 1 < len(text):
            parts.append(text[i : i + 2])
            i += 2
            continue
        if quote == "`" and ch == "$" and i + 1 < len(text) and text[i + 1] == "{":
            depth = 1
            j = i + 2
            while j < len(text) and depth:
                if text[j] == "{":
                    depth += 1
                elif text[j] == "}":
                    depth -= 1
                j += 1
            parts.append(text[i:j])
            i = j
            continue
        if ch == quote:
            return "".join(parts), i + 1
        parts.append(ch)
        i += 1

    raise ValueError(f"unterminated string literal starting at offset {start}")


def _find_call_open(text: str, start: int) -> int | None:
    i = start
    while i < len(text) and text[i].isspace():
        i += 1

    if i < len(text) and text[i] == "<":
        depth = 1
        i += 1
        while i < len(text) and depth:
            if text[i] == "<":
                depth += 1
            elif text[i] == ">":
                depth -= 1
            i += 1
        while i < len(text) and text[i].isspace():
            i += 1

    if i < len(text) and text[i] == "(":
        return i
    return None


def _extract_first_path_argument(text: str, call_open: int) -> str | None:
    depth = 1
    i = call_open + 1
    while i < len(text) and depth:
        ch = text[i]
        if ch in {"'", '"', "`"}:
            value, i = _consume_string_literal(text, i)
            if value.startswith("/api/v1/"):
                return value
            continue
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        i += 1
    return None


def _extract_frontend_calls(text: str) -> dict[tuple[str, str], str]:
    calls: dict[tuple[str, str], str] = {}

    for match in _CALL_TOKEN.finditer(text):
        method = "POST" if match.group(0) == "fetchBlob" else match.group(1).upper()
        call_open = _find_call_open(text, match.end())
        if call_open is None:
            continue
        raw_path = _extract_first_path_argument(text, call_open)
        if raw_path is None:
            continue
        frontend_path = _normalise_path(raw_path)
        calls[(method, frontend_path)] = _apply_frontend_compat(frontend_path)

    return calls


def _iter_api_routes(routes: Iterable[Any]) -> Iterator[APIRoute]:
    """Yield every APIRoute, descending into Starlette >= 1.3 router wrappers.

    Included routers are no longer flattened into `app.routes`; their APIRoutes
    hang off `.original_router.routes`, so recurse to find them all.
    """
    for route in routes:
        if isinstance(route, APIRoute):
            yield route
        children = getattr(route, "routes", None) or getattr(
            getattr(route, "original_router", None), "routes", None
        )
        if children:
            yield from _iter_api_routes(children)


def _backend_routes() -> set[tuple[str, str]]:
    app = create_app()
    routes: set[tuple[str, str]] = set()
    for route in _iter_api_routes(app.routes):
        if not route.path.startswith("/api/v1/"):
            continue
        normalized = _normalise_path(route.path)
        for method in route.methods or set():
            if method in _HTTP_METHODS:
                routes.add((method, normalized))
    return routes


def test_frontend_api_v1_paths_have_backend_coverage() -> None:
    if not _FRONTEND_ENDPOINTS.exists():
        pytest.skip(f"frontend endpoint registry not present at {_FRONTEND_ENDPOINTS}")

    frontend_calls = _extract_frontend_calls(_FRONTEND_ENDPOINTS.read_text(encoding="utf-8"))
    assert len(frontend_calls) >= 250, (
        "frontend endpoint parser extracted unexpectedly few /api/v1 calls"
    )

    backend_routes = _backend_routes()
    missing = [
        f"{method} {frontend_path} -> {resolved_path}"
        for (method, frontend_path), resolved_path in sorted(frontend_calls.items())
        if (method, resolved_path) not in backend_routes
    ]

    assert not missing, "Missing backend coverage for frontend /api/v1 calls:\n" + "\n".join(
        missing
    )
