# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Listening ledger tests
"""Durable admission through real SQLite connections and the public store API."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from fluctara.billing.listening_store import ListeningDenied, ListeningStore
from fluctara.platform.membership import Tier

NOW = datetime(2026, 9, 6, 23, 59, tzinfo=UTC)


def test_concurrent_last_slot_retry_and_restart(tmp_path: Path) -> None:
    path = str(tmp_path / "billing.db")
    stores = [ListeningStore(path) for _ in range(6)]
    try:
        first = stores[0].admit("u", "first", "plan:focus", 1200, Tier.FREE, NOW)
        stores[0].admit("u", "second", "plan:focus", 1200, Tier.FREE, NOW)

        def attempt(index: int) -> bool:
            try:
                stores[index].admit("u", str(index), "plan:focus", 1200, Tier.FREE, NOW)
                return True
            except ListeningDenied:
                return False

        with ThreadPoolExecutor(max_workers=6) as pool:
            assert sum(pool.map(attempt, range(6))) == 1
        assert stores[2].admit("u", "first", "plan:focus", 1200, Tier.FREE, NOW) == first
        assert stores[3].usage("u", Tier.FREE, NOW).remaining == 0
    finally:
        for store in stores:
            store.close()
    reopened = ListeningStore(path)
    try:
        assert reopened.get(first.admission_id, "u") == first
        assert reopened.usage("u", Tier.FREE, NOW).used == 3
        assert reopened.usage("other", Tier.FREE, NOW).used == 0
        assert reopened.usage("u", Tier.FREE, NOW).resets_at == "2026-09-07T00:00:00+00:00"
        assert reopened.usage("u", Tier.FREE, NOW + timedelta(minutes=1)).used == 0
    finally:
        reopened.close()


def test_cancel_start_and_binding() -> None:
    store = ListeningStore(":memory:")
    try:
        a = store.admit("u", "i", "plan:focus", 1200, Tier.FREE, NOW)
        assert store.get(a.admission_id, "other") is None
        assert not store.start(a.admission_id, "other")
        assert not store.cancel(a.admission_id, "other")
        for source, duration in [("plan:other", 1200), ("plan:focus", 1199)]:
            with pytest.raises(ListeningDenied):
                store.admit("u", "i", source, duration, Tier.FREE, NOW)
        assert store.cancel(a.admission_id, "u")
        assert store.usage("u", Tier.FREE, NOW).used == 0
        assert not store.start(a.admission_id, "u")
        with pytest.raises(ListeningDenied):
            store.admit("u", "i", "plan:focus", 1200, Tier.FREE, NOW)
        b = store.admit("u", "retry", "plan:focus", 1200, Tier.FREE, NOW)
        assert store.start(b.admission_id, "u")
        assert store.start(b.admission_id, "u")
        assert not store.cancel(b.admission_id, "u")
        assert store.usage("u", Tier.FREE, NOW).used == 1
    finally:
        store.close()


@pytest.mark.parametrize("tier,cap", [(Tier.FREE, 1200), (Tier.PREMIUM, 3600), (Tier.PRO, 7200)])
def test_duration_boundaries(tier: Tier, cap: int) -> None:
    store = ListeningStore(":memory:")
    try:
        for invalid in [0, -1, float("inf"), float("nan"), cap + 0.01]:
            with pytest.raises(ListeningDenied):
                store.admit("u", "invalid", "plan:focus", invalid, tier, NOW)
        for i in range(3 if tier == Tier.FREE else 8):
            store.admit("u", str(i), "plan:focus", cap, tier, NOW)
        assert store.usage("u", tier, NOW).remaining == (0 if tier == Tier.FREE else None)
        with pytest.raises(ValueError):
            store.admit("", "i", "plan:focus", cap, tier, NOW)
        with pytest.raises(ValueError):
            store.usage("u", tier, NOW.replace(tzinfo=None))
    finally:
        store.close()
