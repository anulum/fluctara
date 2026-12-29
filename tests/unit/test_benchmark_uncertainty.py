# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Benchmark timings carry their uncertainty
"""Check the Type A evaluation against published values and the stored results against it."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from benchmarks.uncertainty import mean_uncertainty

RESULTS = Path(__file__).resolve().parents[2] / "benchmarks" / "results"


def test_the_evaluation_matches_the_gum_thermometer_example() -> None:
    """JCGM 100:2008, 4.4.3 and G.3: twenty readings, 19 degrees of freedom, t95 = 2.09."""
    readings = [96.90, 98.18, 98.25, 98.61, 99.03, 99.49, 99.56, 99.74, 99.89, 100.07]
    readings += [100.33, 100.42, 100.68, 100.95, 101.11, 101.20, 101.57, 101.84, 102.36, 102.72]
    result = mean_uncertainty(readings)
    assert result["count"] == 20
    assert result["mean"] == pytest.approx(100.145, abs=5e-4)
    assert result["standard_uncertainty"] == pytest.approx(0.333, abs=5e-4)
    assert result["coverage_factor"] == pytest.approx(2.09, abs=5e-3)
    assert result["expanded_uncertainty"] == pytest.approx(2.093 * 0.3332, abs=1e-3)


def test_one_sample_has_no_uncertainty_and_none_is_refused() -> None:
    """A single timing shows no scatter; it must not be reported as exact."""
    result = mean_uncertainty([3.0])
    assert result["mean"] == 3.0
    assert result["standard_uncertainty"] is None
    assert result["coverage_factor"] is None
    assert result["expanded_uncertainty"] is None
    with pytest.raises(ValueError, match="at least one sample"):
        mean_uncertainty([])


@pytest.mark.parametrize("record", sorted(RESULTS.glob("*.json")), ids=lambda path: path.name)
def test_no_published_record_names_the_machine_of_its_run(record: Path) -> None:
    """The processor and the system explain a timing; the name of a computer is private."""
    assert not {"host", "hostname", "node"} & json.loads(record.read_text()).keys()


def test_the_stored_device_stages_carry_the_uncertainty_of_their_samples() -> None:
    """The published record may not drift from the samples it retains."""
    stages = json.loads((RESULTS / "device_bench.json").read_text())["python_results"]["stages"]
    assert stages
    for stage in stages.values():
        assert stage["uncertainty_s"] == pytest.approx(mean_uncertainty(stage["samples_s"]))
