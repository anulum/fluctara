# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cymatic patterns with and without the compiled engine
"""Chladni and Faraday patterns are the same with and without the compiled engine.

Each pattern is generated once on the engine and once on the Python reference; the grids
must agree to floating-point rounding, every derived field exactly, and only the
``implementation`` provenance label may differ. Defined only where the engine is installed.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

import fluctara.cymatics.generator as generator
from fluctara.cymatics.generator import CymaticsGenerator

if generator._HAS_RUST:
    PATTERNS: dict[str, tuple[str, dict[str, Any]]] = {
        "chladni 3/5 at 440 Hz": ("chladni", {"m": 3, "n": 5, "frequency": 440.0}),
        "chladni 1/1 at 100 Hz": ("chladni", {"m": 1, "n": 1, "frequency": 100.0}),
        "chladni 7/2 at 963 Hz": ("chladni", {"m": 7, "n": 2, "frequency": 963.0}),
        "faraday at 30 Hz": ("faraday", {"frequency": 30.0}),
        "faraday at 80 Hz, viscous": ("faraday", {"frequency": 80.0, "viscosity": 0.5}),
    }

    def _pattern(
        monkeypatch: pytest.MonkeyPatch, native: bool, method: str, options: dict[str, Any]
    ) -> dict[str, Any]:
        """Generate one pattern on one implementation at a 64-point resolution."""
        monkeypatch.setattr(generator, "_HAS_RUST", native)
        result: dict[str, Any] = getattr(CymaticsGenerator(resolution=64), method)(**options)
        return result

    @pytest.mark.parametrize("name", sorted(PATTERNS))
    def test_both_implementations_generate_the_same_pattern(
        monkeypatch: pytest.MonkeyPatch, name: str
    ) -> None:
        """Grids agree to rounding; every other field except the provenance label is equal."""
        method, options = PATTERNS[name]
        native = _pattern(monkeypatch, True, method, options)
        python = _pattern(monkeypatch, False, method, options)
        np.testing.assert_allclose(
            np.asarray(python.pop("data")), np.asarray(native.pop("data")), rtol=1e-9, atol=1e-12
        )
        assert native.pop("implementation") == "rust"
        assert python.pop("implementation") == "python-reference"
        assert python == native
