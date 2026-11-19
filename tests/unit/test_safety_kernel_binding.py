# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Safety kernel binding halt tests
"""A halted ``RustSafetyKernel`` emits nothing until it is reactivated."""

from __future__ import annotations

from typing import Any

import pytest

fluctara_engine = pytest.importorskip(
    "fluctara_engine",
    reason="native kernel bindings run in the compiled-runtime CI job",
)

INACTIVE = "[KERNEL INTERRUPT: KERNEL INACTIVE]"


def test_a_halt_holds_across_streams_until_reactivated() -> None:
    """A halt holds across streams until reactivated."""
    kernel: Any = fluctara_engine.RustSafetyKernel(0.5)
    assert "COHERENCE LIMIT" in kernel.stream_output(["bad"], lambda _token: 0.1)
    assert kernel.is_active is False
    assert kernel.stream_output(["good ", "text"], lambda _token: 0.9) == INACTIVE
    kernel.reactivate()
    assert kernel.stream_output(["good ", "text"], lambda _token: 0.9) == "good text"


def test_an_emergency_stop_during_a_stream_ends_it_before_the_next_token() -> None:
    """An emergency stop during a stream ends it before the next token."""
    kernel: Any = fluctara_engine.RustSafetyKernel(0.5)
    scored: list[str] = []

    def score(token: str) -> float:
        """Score every token high and halt the kernel while the second one is scored."""
        scored.append(token)
        if len(scored) == 2:
            kernel.emergency_stop()
        return 0.9

    assert kernel.stream_output(["one ", "two ", "three"], score) == INACTIVE
    assert scored == ["one ", "two "]
