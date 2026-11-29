# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Figure safe-region sweep tests
"""Exercise the declared figure search space through the real screening path."""

from __future__ import annotations

import json
import runpy
import sys
from pathlib import Path
from typing import cast

import pytest
import tools.sweep_figures as figure_sweep

from fluctara.cymatics import fields
from fluctara.cymatics import parameter_space as spaces
from fluctara.cymatics.parameter_space import (
    FIGURE_PARAMETER_SPACES,
    FigureParameterSpace,
    ParameterAxis,
    ParameterPoint,
    parameter_points,
)
from tests.unit._perf_budget import perf_budget

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "operations/catalogue/figure_safe_regions.json"
WIDE = 16 / 9


def _space(name: str) -> FigureParameterSpace:
    """Return one live declared figure space by name."""

    return next(space for space in FIGURE_PARAMETER_SPACES if space.figure == name)


def _small_report(aspect: float) -> figure_sweep.SweepReport:
    """Return a typed one-point report for isolated CLI output tests."""

    return {
        "schema_id": "fluctara.figure-safe-regions.v1",
        "resolution": figure_sweep.SWEEP_RESOLUTION,
        "aspect": aspect,
        "geometries": dict(figure_sweep.VIEWING_GEOMETRIES),
        "figures": {
            "fixture": {
                "searched": 1,
                "safe_everywhere": 1,
                "safe_somewhere": 0,
                "points": [],
            }
        },
    }


def test_registry_declares_every_real_field_builder_once() -> None:
    """A missing figure would create an unmeasured route around the envelope."""

    names = [space.figure for space in FIGURE_PARAMETER_SPACES]
    assert len(names) == len(set(names))
    assert set(names) == set(fields.FIELD_BUILDERS)
    assert all(axis.values for space in FIGURE_PARAMETER_SPACES for axis in space.axes)
    assert sum(len(list(parameter_points(space))) for space in FIGURE_PARAMETER_SPACES) == 180


def test_parameter_points_are_the_complete_cartesian_product() -> None:
    """The registry denotes all combinations, including a parameterless figure."""

    declared = FigureParameterSpace(
        "fixture",
        (
            ParameterAxis("count", (1, 2)),
            ParameterAxis("scale", (0.5, 1.0)),
        ),
    )
    assert list(parameter_points(declared)) == [
        {"count": 1, "scale": 0.5},
        {"count": 1, "scale": 1.0},
        {"count": 2, "scale": 0.5},
        {"count": 2, "scale": 1.0},
    ]
    assert list(parameter_points(FigureParameterSpace("parameterless"))) == [{}]


def test_module_parameters_are_restored_after_success_and_failure() -> None:
    """An offline point may not leak its constants into the next render."""

    original_wind = fields.SPIRAL_WIND
    original_arms = fields.SPIRAL_ARMS
    with figure_sweep.module_constants({"SPIRAL_WIND": 7.0, "SPIRAL_ARMS": 2}):
        assert fields.SPIRAL_WIND == 7.0
        assert fields.SPIRAL_ARMS == 2
    assert original_wind == fields.SPIRAL_WIND
    assert original_arms == fields.SPIRAL_ARMS

    with (
        pytest.raises(RuntimeError, match="fixture failure"),
        figure_sweep.module_constants({"SPIRAL_WIND": 9.0}),
    ):
        raise RuntimeError("fixture failure")
    assert original_wind == fields.SPIRAL_WIND


@pytest.mark.parametrize("invalid", [True, "not-numeric"])
def test_module_parameter_registry_rejects_non_numeric_state(
    invalid: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Unexpected mutable field state fails before a sweep can alter it."""

    monkeypatch.setattr(fields, "SPIRAL_WIND", invalid)
    with (
        pytest.raises(figure_sweep.FigureSweepError, match="is not numeric"),
        figure_sweep.module_constants({"SPIRAL_WIND": 7.0}),
    ):
        pytest.fail("an invalid constant must not enter the context")


def test_module_parameter_registry_rejects_an_undeclared_name() -> None:
    """The offline compatibility boundary cannot mutate arbitrary attributes."""

    with (
        pytest.raises(figure_sweep.FigureSweepError, match="unsupported module parameter"),
        figure_sweep.module_constants({"UNKNOWN_PARAMETER": 1.0}),
    ):
        pytest.fail("an unknown constant must not enter the context")


def test_real_parameter_point_is_screened_at_every_viewing_geometry() -> None:
    """The selected Faraday point clears the whole real multi-geometry cycle."""

    outcome = figure_sweep.evaluate(_space("faraday"), {"frequency": 45.0}, WIDE)

    assert outcome["built"]
    assert outcome["safe_everywhere"]
    assert outcome["safe_at"] == list(figure_sweep.VIEWING_GEOMETRIES)
    assert set(outcome["geometries"]) == set(figure_sweep.VIEWING_GEOMETRIES)
    assert all(verdict["passes"] for verdict in outcome["geometries"].values())
    assert all(verdict["area_swing"] >= 1.0 for verdict in outcome["geometries"].values())


def test_unbuildable_point_and_missing_builder_fail_explicitly() -> None:
    """Invalid geometry is recorded; a broken registry is a configuration error."""

    rejected = figure_sweep.evaluate(_space("faraday"), {"frequency": 45.0}, 0.0)
    assert rejected == {
        "built": False,
        "reason": "aspect must be positive",
        "geometries": {},
    }

    with pytest.raises(figure_sweep.FigureSweepError, match="no field builder declared"):
        figure_sweep.evaluate(FigureParameterSpace("missing"), {}, WIDE)


@pytest.fixture(scope="module")
def committed_report() -> figure_sweep.SweepReport:
    """Read the catalogue baseline shared by the figure checks."""
    return cast(figure_sweep.SweepReport, json.loads(REPORT.read_text(encoding="utf-8")))


# Each case traces the full 24-angle, four-distance scan for one parameter point.
@pytest.mark.timeout(perf_budget(30.0))
@pytest.mark.parametrize(
    ("space", "index", "point"),
    [
        pytest.param(space, index, point, id=f"{space.figure}-{index + 1}")
        for space in FIGURE_PARAMETER_SPACES
        for index, point in enumerate(parameter_points(space))
    ],
)
def test_real_sweep_matches_the_committed_safe_region_report(
    space: FigureParameterSpace,
    index: int,
    point: ParameterPoint,
    committed_report: figure_sweep.SweepReport,
) -> None:
    """Compare a live screening result with its exact catalogue entry."""

    outcome = figure_sweep.evaluate(space, point, WIDE)
    assert (
        figure_sweep.PointResult(parameters=point, **outcome)
        == (committed_report["figures"][space.figure]["points"][index])
    )


def test_committed_report_covers_all_figures_and_preserves_spiral_symmetry(
    committed_report: figure_sweep.SweepReport,
) -> None:
    """The independently verified figure reports retain both spiral hands."""

    assert committed_report["schema_id"] == "fluctara.figure-safe-regions.v1"
    assert committed_report["aspect"] == WIDE
    assert committed_report["resolution"] == figure_sweep.SWEEP_RESOLUTION
    assert committed_report["geometries"] == figure_sweep.VIEWING_GEOMETRIES
    figures = committed_report["figures"]
    assert set(figures) == set(fields.FIELD_BUILDERS)
    for space in FIGURE_PARAMETER_SPACES:
        result = figures[space.figure]
        assert result["searched"] == len(result["points"]) == len(list(parameter_points(space)))
        assert result["safe_everywhere"] == sum(
            bool(p.get("safe_everywhere")) for p in result["points"]
        )
        assert result["safe_somewhere"] == sum(
            bool(p.get("safe_at")) and not p.get("safe_everywhere") for p in result["points"]
        )
    assert figures["spiral-left"]["searched"] == figures["spiral-right"]["searched"] == 36
    left_classification = [
        (point["parameters"], point["built"], point.get("safe_everywhere"), point.get("safe_at"))
        for point in figures["spiral-left"]["points"]
    ]
    right_classification = [
        (point["parameters"], point["built"], point.get("safe_everywhere"), point.get("safe_at"))
        for point in figures["spiral-right"]["points"]
    ]
    assert left_classification == right_classification


@pytest.mark.parametrize("value", ["not-a-number", "0", "nan", "inf"])
def test_cli_rejects_non_positive_or_non_finite_aspects(value: str) -> None:
    """The command refuses a report whose viewing frame cannot exist."""

    with pytest.raises(SystemExit, match="2"):
        figure_sweep.main(["--aspect", value])


def test_cli_writes_only_when_requested(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Dry operation is non-mutating; --write emits canonical deterministic JSON."""

    output = tmp_path / "figure_safe_regions.json"
    monkeypatch.setattr(figure_sweep, "REPO", tmp_path)
    monkeypatch.setattr(figure_sweep, "REPORT_PATH", output)
    monkeypatch.setattr(figure_sweep, "sweep", _small_report)

    assert figure_sweep.main(["--aspect", "1.5"]) == 0
    assert not output.exists()
    assert "1 parameter points, 1 safe" in capsys.readouterr().out

    assert figure_sweep.main(["--aspect", "1.5", "--write"]) == 0
    expected = json.dumps(_small_report(1.5), indent=2, sort_keys=True) + "\n"
    assert output.read_text(encoding="utf-8") == expected
    assert "written:" in capsys.readouterr().out


@pytest.mark.timeout(perf_budget(45.0))
def test_script_entrypoint_runs_real_screening(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The executable path reaches the real Faraday builder and cycle screen."""

    monkeypatch.setattr(spaces, "FIGURE_PARAMETER_SPACES", (_space("faraday"),))
    monkeypatch.setattr(sys, "argv", ["sweep_figures.py", "--aspect", "1.5"])

    with pytest.raises(SystemExit, match="0"):
        runpy.run_path(str(ROOT / "tools/sweep_figures.py"), run_name="__main__")
    assert "figure-sweep: 5 parameter points" in capsys.readouterr().out
