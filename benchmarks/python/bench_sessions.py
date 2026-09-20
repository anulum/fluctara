# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Session store benchmarks
"""Session store benchmarks via pytest-benchmark.

Run: pytest benchmarks/python/bench_sessions.py --benchmark-only
"""

from __future__ import annotations

from typing import Any

import pytest

from fluctara.db.sessions import SessionStore


@pytest.fixture
def store() -> SessionStore:
    return SessionStore()


def test_bench_create(benchmark: Any, store: SessionStore) -> None:
    benchmark(store.create, protocol_id="bench_proto")


def test_bench_create_with_state(benchmark: Any, store: SessionStore) -> None:
    benchmark(store.create, protocol_id="bench", state={"step": 0, "data": [1, 2, 3]})


def test_bench_get(benchmark: Any, store: SessionStore) -> None:
    s = store.create(protocol_id="bench")
    benchmark(store.get, s.id)


def test_bench_list_recent(benchmark: Any, store: SessionStore) -> None:
    for i in range(50):
        store.create(protocol_id=f"bench_{i}")
    benchmark(store.list_recent, 20)


def test_bench_update(benchmark: Any, store: SessionStore) -> None:
    s = store.create(protocol_id="bench")
    benchmark(store.update, s.id, duration_s=300.0, evs_grade="A")
