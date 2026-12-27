# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device listener lifetimes
"""Exercise changes to live queue subscriptions during frame delivery."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from queue import Empty, Queue
from types import CodeType
from typing import Any

import pytest

from fluctara.devices.catalog import DeviceType
from fluctara.devices.frames import SignalChannel, SignalFrameFactory
from fluctara.devices.listeners import DeviceSubscription
from fluctara.devices.orchestrator import DeviceOrchestrator
from tests.unit._device_events import at_entry


def _frames(queue: Queue[dict[str, Any]]) -> list[dict[str, Any]]:
    """Collect submitted frames alongside an active generator's independent heart ticks."""
    frames: list[dict[str, Any]] = []
    while True:
        try:
            item = queue.get_nowait()
        except Empty:
            return frames
        if "frame" in item:
            frames.append(item)


@pytest.mark.parametrize("scope", [None, "alice"], ids=["all", "account"])
@pytest.mark.parametrize("replacement", [None, "alice", "bob"], ids=["stop", "renew", "switch"])
def test_removal_during_delivery_retires_the_old_subscription(
    scope: str | None, replacement: str | None
) -> None:
    """The next queue in a dispatch must still belong to the subscription chosen at its start."""
    manager = DeviceOrchestrator()
    first: Queue[dict[str, Any]] = Queue()
    second: Queue[dict[str, Any]] = Queue()
    manager.add_listener(first)
    manager.add_listener(second, owner=scope)
    key = manager.connect(DeviceType.SYNTHETIC_HR, owner="alice")["device_id"]
    source = SignalFrameFactory(
        stream_id="intervals",
        source_id=key,
        source_kind="synthetic.hr",
        channels=[SignalChannel("rr", "heart.rr", "ms")],
        sample_rate_hz=1,
        epoch_id="session",
        simulated=True,
    )
    retired = False

    def retire_second(_code: CodeType) -> None:
        """Stop the other subscription as the first queue receives its frame."""
        nonlocal retired
        if not retired:
            retired = True
            manager.remove_listener(second)
            if replacement is not None:
                manager.add_listener(second, owner=replacement)

    try:
        before = source.build([[850.0]], ticks=0, sequence=1)
        delivered = manager.ingest_frame(key, before, owner="alice")
        assert _frames(second) == [delivered]

        during = source.build([[900.0]], ticks=1, sequence=2)
        with at_entry(retire_second, Queue.put_nowait.__code__):
            current = manager.ingest_frame(key, during, owner="alice")
        assert retired
        after = source.build([[950.0]], ticks=2, sequence=3)
        following = manager.ingest_frame(key, after, owner="alice")
    finally:
        manager.disconnect(key, owner="alice")
        manager.remove_listener(first)
        manager.remove_listener(second)
    assert _frames(first) == [delivered, current, following]
    assert _frames(second) == ([following] if replacement == "alice" else [])
    assert manager.listener_drops == 0


def test_concurrent_removals_cannot_cancel_a_new_registration() -> None:
    """Finish the first removal after a second caller has registered a fresh subscription."""
    manager = DeviceOrchestrator()
    listener: Queue[dict[str, Any]] = Queue()
    manager.add_listener(listener, owner="alice")

    def replace() -> None:
        """Remove the old account and start a separate subscription before delivery."""
        manager.remove_listener(listener)
        manager.add_listener(listener, owner="bob")

    with ThreadPoolExecutor(max_workers=1) as pool:

        def change_account(_code: CodeType) -> None:
            """Let the other caller finish removal and registration first."""
            pool.submit(replace).result(timeout=120)

        with at_entry(change_account, DeviceSubscription.retire.__code__):
            manager.remove_listener(listener)
    with pytest.raises(ValueError, match="owner"):
        manager.add_listener(listener, owner="alice")
    device = manager.connect(DeviceType.SYNTHETIC_HR, owner="bob")["device_id"]
    try:
        assert listener.get(timeout=120)["device_id"] == device
    finally:
        manager.disconnect(device, owner="bob")
        manager.remove_listener(listener)
