# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Entrainment Engine Requires Rust
"""Fallback-contract tests: without the Rust engine every ``ProtocolRunner``
construction path raises ``RuntimeError`` via ``_require_rust``.

These run only when the Rust extension is absent; in a Rust-enabled build the
raise branch is unreachable, so the whole module is skipped. Their sole purpose
is to pin the no-Rust degradation path, which the Rust-required suite in
``test_entrainment_engine`` (``skipif(not _HAS_RUST)``) cannot exercise — making
this file the only cover of the raise body in the pure-Python coverage matrix.
"""

from __future__ import annotations

import pytest

from fluctara.entrainment.runner import _HAS_RUST, ProtocolRunner, _require_rust

pytestmark = pytest.mark.skipif(
    _HAS_RUST, reason="Rust engine built — raise paths only run without Rust"
)


class TestProtocolRunnerRequiresRust:
    """The internal guard and every constructor path raise without Rust."""

    def test_require_rust_raises_with_named_message(self) -> None:
        with pytest.raises(RuntimeError, match="ProtocolRunner requires the Rust engine"):
            _require_rust("ProtocolRunner")

    def test_engine_construction_raises(self) -> None:
        with pytest.raises(RuntimeError, match="requires the Rust engine"):
            ProtocolRunner()

    def test_engine_construction_with_explicit_protocol_raises(self) -> None:
        with pytest.raises(RuntimeError, match="requires the Rust engine"):
            ProtocolRunner("instant_calm")
