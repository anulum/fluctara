# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Audio engine refusal text tests
"""Authored engine refusals reach callers as written; any other engine text is logged only."""

from __future__ import annotations

from pathlib import Path

import pytest

from fluctara.api.v1 import audio as audio_api
from fluctara.audio.soundscape_library import SoundscapeSourceNotFoundError

ROOT = Path(__file__).resolve().parents[2]
RUST_ENGINE = ROOT / "fluctara-rs" / "crates" / "fluctara-audio" / "src" / "generative.rs"
PYTHON_ENGINE = ROOT / "src" / "fluctara" / "audio" / "synthesizer.py"


def test_every_passed_sentence_is_authored_verbatim_in_an_engine() -> None:
    """The pass-through list cannot drift from the sentences the engines actually raise."""
    sources = RUST_ENGINE.read_text(encoding="utf-8") + PYTHON_ENGINE.read_text(encoding="utf-8")
    for sentence in audio_api._AUTHORED_ENGINE_REFUSALS:
        assert f'"{sentence}"' in sources, sentence


@pytest.mark.parametrize("sentence", sorted(audio_api._AUTHORED_ENGINE_REFUSALS))
def test_authored_engine_refusal_is_returned_as_written(sentence: str) -> None:
    """An authored refusal keeps its 503 and its own words."""
    error = audio_api._rust_unavailable(RuntimeError(sentence))
    assert (error.status_code, error.detail) == (503, sentence)


@pytest.mark.parametrize(
    "native",
    [
        "Generative input shape is invalid: [ONNXRuntimeError] : 2 : INVALID_ARGUMENT",
        "authoritative environmental mixer unavailable; rebuild fluctara_engine",
        "fluctara_engine not available",
    ],
)
def test_other_engine_text_is_masked_and_logged(
    caplog: pytest.LogCaptureFixture, native: str
) -> None:
    """Native runtime text and operator diagnostics stay in the log."""
    error = audio_api._rust_unavailable(RuntimeError(native))
    assert (error.status_code, error.detail) == (503, audio_api.ENGINE_UNAVAILABLE)
    assert f"audio engine unavailable: {native}" in caplog.text


def test_missing_soundscape_source_reads_without_key_error_quotes() -> None:
    """The not-found refusal is a KeyError whose text is the plain sentence."""
    error = SoundscapeSourceNotFoundError("soundscape source version not found")
    assert isinstance(error, KeyError)
    assert str(error) == "soundscape source version not found"
    assert str(SoundscapeSourceNotFoundError()) == "soundscape source version not found"
