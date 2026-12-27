# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Temporal package tests
"""Exercise the public lazy temporal package facade."""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

import fluctara.temporal as temporal


def test_temporal_package_import_defers_the_analyzer() -> None:
    code = """
import json
import sys

import fluctara.temporal as temporal

print(json.dumps({
    "analyzer_loaded": "fluctara.temporal.analyzer" in sys.modules,
    "exports": temporal.__all__,
}))
"""
    completed = subprocess.run(
        [sys.executable, "-c", code],
        check=True,
        capture_output=True,
        text=True,
        timeout=300,
    )
    result = json.loads(completed.stdout)

    assert result["analyzer_loaded"] is False
    assert result["exports"] == temporal.__all__


def test_temporal_package_resolves_its_public_export_to_the_analyzer() -> None:
    from fluctara.temporal.analyzer import TemporalAnalyzer

    assert temporal.TemporalAnalyzer is TemporalAnalyzer


def test_temporal_package_rejects_an_unknown_public_export() -> None:
    unknown_name = "unknown_temporal_export"
    with pytest.raises(
        AttributeError,
        match="module 'fluctara.temporal' has no attribute 'unknown_temporal_export'",
    ):
        getattr(temporal, unknown_name)
