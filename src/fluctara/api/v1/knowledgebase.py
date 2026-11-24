# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Knowledge Base
"""Knowledge-base search endpoints. Single responsibility: keyword
and category search over the offline knowledge store, plus
single-entry retrieval.

Previously bundled in `cgp.py`; split per SHARED_CONTEXT rule 10.
Engine (`fluctara.intelligence.knowledge`) imports lazily inside
`_get_kb` — contract covered by
`tests/unit/test_startup.py::test_knowledgebase_defers_engine`.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter
from pydantic import BaseModel, Field, StrictInt

from fluctara.api.v1.deps import MAX_LIST_LIMIT, ListLimit

if TYPE_CHECKING:
    from fluctara.intelligence.knowledge import KnowledgeBase


kb_router = APIRouter(prefix="/api/v1/knowledge", tags=["knowledge"])
_kb: KnowledgeBase | None = None


def _get_kb() -> KnowledgeBase:
    global _kb
    if _kb is None:
        from fluctara.intelligence.knowledge import KnowledgeBase

        _kb = KnowledgeBase()
    return _kb


class KnowledgeSearchRequest(BaseModel):
    """A knowledge-base search: the query, an optional category and 1–200 results.

    ``limit`` is an integer; a JSON boolean is refused, not read as 1.
    """

    query: str
    category: str | None = None
    limit: StrictInt = Field(10, ge=1, le=MAX_LIST_LIMIT)


@kb_router.get("/search")
async def kb_search(
    q: str, category: str | None = None, limit: ListLimit = 10
) -> list[dict[str, Any]]:
    """Entries matching ``q`` (optionally in ``category``); ``limit`` 1–200 (default 10)."""
    return [asdict(e) for e in _get_kb().search(q, category, limit)]


@kb_router.post("/search")
async def kb_search_post(req: KnowledgeSearchRequest) -> list[dict[str, Any]]:
    """The same search with the parameters in the body; ``limit`` 1–200 (default 10)."""
    return [asdict(e) for e in _get_kb().search(req.query, req.category, req.limit)]


@kb_router.get("/categories")
async def kb_categories() -> list[str]:
    return _get_kb().list_categories()


@kb_router.get("/{entry_id}")
async def kb_get(entry_id: str) -> Any:
    entry = _get_kb().get(entry_id)
    return asdict(entry) if entry else {"error": "Not found"}
