# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Real Studio FFI receiver-borrow custody
"""Reject concurrent state access while genuine detached native rendering owns its receiver."""

import threading
import time
from collections.abc import Callable
from typing import cast

import pytest

from tests.unit.test_studio_export_ffi import RawTonalStream, constructor


@pytest.mark.parametrize(
    "kind,method",
    [
        ("RustStudioTonalStream", "phase"),
        ("RustStudioTonalStream", "reset"),
        ("RustStudioNoiseStream", "reset"),
    ],
)
def test_detached_native_block_refuses_concurrent_receiver_access(kind: str, method: str) -> None:
    """Use real threads/native blocks to verify borrow refusal through public methods.

    Parameters
    ----------
    kind : str
        Actual compiled tonal or noise generator.
    method : str
        Public phase observation or state reset attempted during rendering.

    Notes
    -----
    No borrow flag, native function or scheduling clock is replaced. A completed
    genuine block precedes contention; the worker stops and joins before return.
    """
    arguments = (
        (44100, (220.0, 230.0, 10.0), 0.25, (True, 0.5, 220), (0.0, 0.0, 0.0))
        if kind == "RustStudioTonalStream"
        else (42, "pink", 0.25)
    )
    actual = constructor(kind)(*arguments)
    first = actual.generate(65536)
    samples = first[0] if isinstance(first, tuple) else first
    assert isinstance(samples, list) and len(samples) == 65536 and any(samples)
    action: Callable[[], object] = (
        cast(RawTonalStream, actual).phase if method == "phase" else actual.reset
    )
    ready, stop = threading.Event(), threading.Event()
    failures: list[BaseException] = []
    completed: list[int] = []

    def render() -> None:
        """Render actual bounded blocks while retaining PyO3's real mutable receiver lease."""
        ready.set()
        try:
            while not stop.is_set():
                try:
                    block = actual.generate(65536)
                except RuntimeError as failure:
                    # A successful simultaneous observer can briefly win the borrow.
                    assert "borrow" in str(failure).lower()
                    time.sleep(0)
                    continue
                frames = block[0] if isinstance(block, tuple) else block
                assert isinstance(frames, list) and len(frames) == 65536
                completed.append(len(frames))
        except BaseException as failure:
            failures.append(failure)

    worker = threading.Thread(target=render, name="studio-native-borrow-probe")
    worker.start()
    refused = False
    try:
        assert ready.wait(timeout=120)
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            try:
                action()
            except RuntimeError as failure:
                assert "borrow" in str(failure).lower()
                refused = True
                break
            time.sleep(0.0001)
    finally:
        stop.set()
        worker.join(timeout=120)
    assert not worker.is_alive() and not failures
    assert refused and completed
