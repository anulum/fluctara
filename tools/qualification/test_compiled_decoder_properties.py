# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Generated conformance cases for the compiled oscillator program
"""Exercise the Python seed parser and the installed Rust program decoder."""

from __future__ import annotations

import json

import pytest
from fluctara_engine import RustCompiledKuramoto
from hypothesis import example, given, settings
from hypothesis import strategies as st

from fluctara.scpn.kuramoto_compiler import (
    CompiledKuramotoRefusalError,
    KuramotoProtocolCompiler,
    compute_program_sha256,
    parse_seed_decimal,
)
from fluctara.scpn.kuramoto_reference import ReferenceCompiledKuramotoV1

_MAX_SEED = (1 << 64) - 1
_SEPARATORS = ((",", ":"), (", ", ": "), (",\n", ": "))


@settings(max_examples=128, derandomize=True)
@example(seed=0, format_index=0)
@example(seed=1 << 53, format_index=1)
@example(seed=_MAX_SEED, format_index=2)
@given(seed=st.integers(0, _MAX_SEED), format_index=st.integers(0, len(_SEPARATORS) - 1))
def test_compiled_decoder_preserves_seed_and_reference_trajectory(
    seed: int, format_index: int
) -> None:
    """Keep seed precision and numerical behavior across valid JSON whitespace."""
    parsed_seed = parse_seed_decimal(str(seed))
    assert parsed_seed == seed
    artifact = KuramotoProtocolCompiler.compile(seed=parsed_seed)
    rendered = json.dumps(artifact.payload, separators=_SEPARATORS[format_index], allow_nan=False)
    native = RustCompiledKuramoto(rendered).step(2)
    reference = ReferenceCompiledKuramotoV1(json.loads(rendered)).step(2)

    assert native["program_sha256"] == artifact.program_sha256
    assert native["step_count"] == reference["step_count"] == 2
    assert native["theta"] == pytest.approx(reference["theta"], abs=1e-12, rel=0)
    assert native["r_global"] == pytest.approx(reference["r_global"], abs=1e-12, rel=0)


@settings(max_examples=96, derandomize=True)
@example(seed=-1)
@example(seed=_MAX_SEED + 1)
@given(seed=st.one_of(st.integers(-1024, -1), st.integers(_MAX_SEED + 1, _MAX_SEED + 1024)))
def test_compiled_decoder_refuses_out_of_range_seeds(seed: int) -> None:
    """Both representations reject integers outside the supported 64-bit domain."""
    artifact = KuramotoProtocolCompiler.compile()
    program = dict(artifact.payload, seed=seed)
    program["program_sha256"] = compute_program_sha256(program)
    with pytest.raises(CompiledKuramotoRefusalError, match="seed_decimal"):
        parse_seed_decimal(str(seed))
    with pytest.raises(ValueError, match="not valid schema v1 JSON"):
        RustCompiledKuramoto(json.dumps(program, allow_nan=False))
