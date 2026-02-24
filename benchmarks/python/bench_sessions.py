# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Session store benchmarks via pytest-benchmark.

Run: pytest benchmarks/python/bench_sessions.py --benchmark-only
"""

from __future__ import annotations

import pytest

from fluctara.db.sessions import SessionStore


@pytest.fixture
def store():
    return SessionStore()


def test_bench_create(benchmark, store):
    benchmark(store.create, protocol_id="bench_proto")


def test_bench_create_with_state(benchmark, store):
    benchmark(store.create, protocol_id="bench", state={"step": 0, "data": [1, 2, 3]})


def test_bench_get(benchmark, store):
    s = store.create(protocol_id="bench")
    benchmark(store.get, s.id)


def test_bench_list_recent(benchmark, store):
    for i in range(50):
        store.create(protocol_id=f"bench_{i}")
    benchmark(store.list_recent, 20)


def test_bench_update(benchmark, store):
    s = store.create(protocol_id="bench")
    benchmark(store.update, s.id, duration_s=300.0, evs_grade="A")
