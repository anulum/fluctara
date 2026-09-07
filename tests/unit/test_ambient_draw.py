# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Stateless draw tests
"""Hold the draw to agreeing with itself and with the engine that already uses it.

Two claims matter here and neither can be taken on inspection. The first is that
the readable scalar form and the vectorised form a render actually calls return
the same numbers — two implementations of one algorithm drift silently
otherwise. The second is that both agree with the Rust generator, which is
checked against the compiled engine rather than against a fixture this file
generated: the legacy preview path for an unrecognised soundscape is exactly
`hash_noise(seed, frame, 9) · 0.25`, which exposes the draw across the language
boundary with nothing else mixed into it.
"""

from __future__ import annotations

import numpy as np
import pytest

from fluctara.audio.ambient_draw import hash_unit, hash_unit_series

SEEDS = (0, 1, 42, 2**63, 2**64 - 1)
LANES = (0, 1, 9, 2**32)


@pytest.mark.parametrize("seed", SEEDS)
@pytest.mark.parametrize("lane", LANES)
def test_the_scalar_and_series_forms_agree_exactly(seed: int, lane: int) -> None:
    """The readable form and the form a render calls return the same numbers."""
    indices = np.array([0, 1, 2, 17, 4_096, 2**40, 2**64 - 1], dtype=np.uint64)

    series = hash_unit_series(seed, indices, lane)
    scalar = np.array([hash_unit(seed, int(index), lane) for index in indices])

    np.testing.assert_array_equal(series, scalar)


def test_every_draw_lies_in_the_unit_interval() -> None:
    """A draw is used to index and to weight, so it must never reach one."""
    indices = np.arange(100_000, dtype=np.uint64)

    drawn = hash_unit_series(7, indices, 0)

    assert float(drawn.min()) >= 0.0
    assert float(drawn.max()) < 1.0


def test_separate_lanes_ask_separate_questions() -> None:
    """Two decisions at one index must not be tied to each other."""
    indices = np.arange(20_000, dtype=np.uint64)

    first = hash_unit_series(3, indices, 0)
    second = hash_unit_series(3, indices, 1)

    assert not np.array_equal(first, second)
    assert abs(float(np.corrcoef(first, second)[0, 1])) < 0.02


def test_separate_seeds_give_separate_material() -> None:
    """A source's seed is what makes two sources of one texture different."""
    indices = np.arange(10_000, dtype=np.uint64)

    assert not np.array_equal(
        hash_unit_series(1, indices, 0),
        hash_unit_series(2, indices, 0),
    )


def test_the_draw_matches_the_compiled_engine() -> None:
    """Python and Rust draw the same numbers, checked against the engine itself."""
    engine = pytest.importorskip("fluctara_engine")
    seed = 12_345
    samples, _ = engine.py_generate_soundscape("custom", 48_000, 0.25, 1.0, seed)
    native = np.asarray(samples, dtype=np.float32)

    indices = np.arange(native.shape[0], dtype=np.uint64)
    mirrored = ((hash_unit_series(seed, indices, 9) * 2.0 - 1.0) * 0.25).astype(np.float32)

    np.testing.assert_array_equal(native, mirrored)
