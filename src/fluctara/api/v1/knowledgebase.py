# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Knowledge Base
"""Offline knowledge base search and retrieval.

Search by keyword or category and retrieve individual entries.

Previously bundled in `cgp.py`; split per SHARED_CONTEXT rule 10.
Engine (`fluctara.intelligence.knowledge`) imports lazily inside
`_get_kb` — contract covered by
`tests/unit/test_startup.py::test_knowledgebase_defers_engine`.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict
from threading import Lock
from typing import Annotated, NamedTuple

from fastapi import APIRouter, HTTPException, Path, Query
from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, field_validator

from fluctara.api.v1.deps import MAX_LIST_LIMIT, ListLimit

MAX_QUERY_LENGTH = 200
MAX_TOKEN_LENGTH = 64


class _KnowledgeView(NamedTuple):
    """Typed operations bound to the lazily initialised knowledge store."""

    search: Callable[[str, str | None, int], list[dict[str, object]]]
    list_categories: Callable[[], list[str]]
    get: Callable[[str], dict[str, object] | None]


kb_router = APIRouter(prefix="/api/v1/knowledge", tags=["knowledge"])
_kb: _KnowledgeView | None = None
_init_lock = Lock()


def _has_control_character(value: str) -> bool:
    """Return True when a string contains an ASCII control character."""
    return any(ord(char) < 32 or ord(char) == 127 for char in value)


def _get_kb() -> _KnowledgeView:
    """Initialise and cache the offline knowledge store on first request."""
    global _kb
    with _init_lock:
        if _kb is None:
            from fluctara.intelligence.knowledge import KnowledgeBase

            store = KnowledgeBase()
            _kb = _KnowledgeView(
                search=lambda query, category, limit: [
                    asdict(entry) for entry in store.search(query, category, limit)
                ],
                list_categories=store.list_categories,
                get=lambda entry_id: (
                    None if (found := store.get(entry_id)) is None else asdict(found)
                ),
            )
        return _kb


class KnowledgeSearchRequest(BaseModel):
    """A knowledge-base search: the query, an optional category and 1–200 results.

    ``limit`` is an integer; a JSON boolean is refused, not read as 1.
    """

    model_config = ConfigDict(extra="forbid")

    query: StrictStr = Field(max_length=MAX_QUERY_LENGTH)
    category: StrictStr | None = Field(default=None, min_length=1, max_length=MAX_TOKEN_LENGTH)
    limit: StrictInt = Field(10, ge=1, le=MAX_LIST_LIMIT)

    @field_validator("query")
    @classmethod
    def _check_query(cls, value: str) -> str:
        """Reject ASCII control characters in the body search query."""
        if _has_control_character(value):
            raise ValueError("query must not contain control characters")
        return value

    @field_validator("category")
    @classmethod
    def _check_category(cls, value: str | None) -> str | None:
        """Reject blank or control-character category filters."""
        if value is not None and (not value.strip() or _has_control_character(value)):
            raise ValueError("category must be a non-blank printable identifier")
        return value


@kb_router.get("/search")
async def kb_search(
    q: Annotated[str, Query(max_length=MAX_QUERY_LENGTH)],
    category: Annotated[str | None, Query(min_length=1, max_length=MAX_TOKEN_LENGTH)] = None,
    limit: ListLimit = 10,
) -> list[dict[str, object]]:
    """Return entries matching ``q`` (optionally in ``category``); ``limit`` 1–200 (default 10).

    Parameters
    ----------
    q : Annotated[str, Query(max_length=MAX_QUERY_LENGTH)]
        Case-insensitive search substring up to 200 printable characters.
    category : Annotated[str | None, Query(min_length=1, max_length=MAX_TOKEN_LENGTH)]
        Optional non-blank category filter up to 64 printable characters.
        Defaults to ``None``.
    limit : ListLimit
        Maximum number of entries to return, bounded between 1 and 200.
        Defaults to ``10``.

    Returns
    -------
    list[dict[str, object]]
        Serialised knowledge-base entries matching the query parameters.

    Raises
    ------
    HTTPException
        Status 422 when ``q`` contains control characters or ``category`` is
        blank or contains control characters.
    """
    if _has_control_character(q):
        raise HTTPException(status_code=422, detail="query must not contain control characters")
    if category is not None and (not category.strip() or _has_control_character(category)):
        raise HTTPException(
            status_code=422,
            detail="category must be a non-blank printable identifier",
        )
    return _get_kb().search(q, category, limit)


@kb_router.post("/search")
async def kb_search_post(req: KnowledgeSearchRequest) -> list[dict[str, object]]:
    """Run the same bounded search from a validated JSON body; ``limit`` 1–200 (default 10).

    Parameters
    ----------
    req : KnowledgeSearchRequest
        Strict search payload forbidding extra keys, non-strings, and control characters.

    Returns
    -------
    list[dict[str, object]]
        Serialised knowledge-base entries matching ``req``.
    """
    return _get_kb().search(req.query, req.category, req.limit)


@kb_router.get("/categories")
async def kb_categories() -> list[str]:
    """Return the sorted list of distinct categories present in the knowledge base.

    Returns
    -------
    list[str]
        Alphabetically ordered unique category names.
    """
    return _get_kb().list_categories()


@kb_router.get("/{entry_id}")
async def kb_get(
    entry_id: Annotated[str, Path(min_length=1, max_length=MAX_TOKEN_LENGTH)],
) -> dict[str, object]:
    """Return one knowledge entry by identifier, or a not-found payload when absent.

    Parameters
    ----------
    entry_id : Annotated[str, Path(min_length=1, max_length=MAX_TOKEN_LENGTH)]
        Non-blank printable entry identifier up to 64 characters.

    Returns
    -------
    dict[str, object]
        Serialised entry mapping when found, or ``{"error": "Not found"}``.

    Raises
    ------
    HTTPException
        Status 422 when ``entry_id`` is blank or contains control characters.
    """
    if not entry_id.strip() or _has_control_character(entry_id):
        raise HTTPException(
            status_code=422,
            detail="entry_id must be a non-blank printable identifier",
        )
    entry = _get_kb().get(entry_id)
    return entry if entry is not None else {"error": "Not found"}
