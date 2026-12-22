# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
"""Continuous seeded noise-state regression tests."""

from __future__ import annotations

from typing import Literal

import numpy as np
import pytest

from fluctara.audio import synthesizer


@pytest.mark.parametrize("color", ["white", "pink", "brown", "blue", "violet"])
def test_chunked_stream_equals_one_continuous_render(
    color: Literal["white", "pink", "brown", "blue", "violet"],
) -> None:
    params = synthesizer.NoiseParams(color=color, amplitude=0.3, seed=42)
    chunked = synthesizer.NoiseStream(params)
    chunks = np.concatenate([chunked.generate(4_096), chunked.generate(8_192)])
    whole = synthesizer.NoiseStream(params).generate(12_288)
    assert np.array_equal(chunks, whole)


def test_reset_replays_rng_and_filter_state() -> None:
    stream = synthesizer.NoiseStream(synthesizer.NoiseParams(color="pink", amplitude=0.4, seed=73))
    first = stream.generate(8_192)
    stream.generate(1_024)
    stream.reset()
    assert np.array_equal(first, stream.generate(8_192))


def test_stream_memory_is_constant_size() -> None:
    stream = synthesizer.NoiseStream(synthesizer.NoiseParams())
    first = stream.generate(128)
    second = stream.generate(65_536)
    assert first.nbytes == 512
    assert second.nbytes == 262_144
    assert not hasattr(stream, "_history")


def test_the_numpy_floor_refuses_a_negative_sample_count_itself() -> None:
    """The generator used without the compiled engine keeps the engine's own refusal."""
    generator = synthesizer._PythonNoiseGenerator(seed=7)
    with pytest.raises(ValueError, match="n_samples must be non-negative"):
        generator.generate("white", 0.2, -1)
    assert generator.generate("white", 0.2, 0).size == 0


def test_negative_sample_count_fails_closed() -> None:
    with pytest.raises(ValueError, match="non-negative"):
        synthesizer.NoiseStream(synthesizer.NoiseParams()).generate(-1)


def test_numpy_fallback_preserves_chunk_and_reset_semantics(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(synthesizer, "_HAS_RUST", False)
    params = synthesizer.NoiseParams(color="violet", amplitude=0.3, seed=19)
    stream = synthesizer.NoiseStream(params)
    first = stream.generate(2_048)
    second = stream.generate(2_048)
    stream.reset()
    assert np.array_equal(np.concatenate([first, second]), stream.generate(4_096))
