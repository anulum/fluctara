# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Generative ONNX contract fixture drift guard
"""Keep the committed ONNX contract graphs identical to their generator.

The Rust engine tests and the Python generative tests read the committed files.
A hand edit, a partial regeneration or a generator change that was not committed
with its output would make those tests exercise graphs no one can reproduce.
"""

from pathlib import Path

from tests.fixtures.generative_onnx_models import (
    FIXTURE_DIRECTORY,
    LATENT_DIM,
    TILE_REPEATS,
    build_fixtures,
    write_fixtures,
)


def test_committed_fixture_files_are_exactly_the_generator_output() -> None:
    """Every committed file matches, and no committed file lacks a generator entry."""
    expected = build_fixtures()
    committed = {path.name: path.read_bytes() for path in FIXTURE_DIRECTORY.iterdir()}
    assert committed == expected


def test_generation_is_deterministic_and_writes_every_fixture(tmp_path: Path) -> None:
    """Two runs write byte-identical files, so regeneration is reviewable as a diff."""
    first = {path.name: path.read_bytes() for path in write_fixtures(tmp_path / "first")}
    second = {path.name: path.read_bytes() for path in write_fixtures(tmp_path / "second")}
    assert first == second == build_fixtures()
    assert LATENT_DIM * TILE_REPEATS == 800
