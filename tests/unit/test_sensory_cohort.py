# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Landmark cohort CLI tests
"""Exercise paired estimates, refusals and malformed input."""

import json
import sys
from pathlib import Path

import numpy as np
import pytest
from scripts.validate_sensory_cohort import main

from tests.unit.sensory_contracts import contract, validate_report


@pytest.fixture
def run_cohort(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    path = tmp_path / "pairs.json"
    monkeypatch.setattr(sys, "argv", ["validate_sensory_cohort.py", str(path)])

    def run(cases, unit="mm"):
        path.write_text(json.dumps(dict(unit=unit, cases=cases)))
        main()
        contract("motion.pairs").validate(json.loads(path.read_bytes()))
        result = json.loads(capsys.readouterr().out)
        validate_report("motion.cohort", result)
        return result

    return run


def test_reserved_neighbour(run_cohort):
    """Changing one held-out match must leave the fit intact."""
    rng = np.random.default_rng(18)
    v = rng.normal(size=(16, 3))
    v *= 100 / np.linalg.norm(v, axis=1)[:, None]
    x = np.vstack((v, -v, [0, 0, 0]))
    x[-1] = x[0] * 1.099999
    x[0] *= 1.1
    y = x[:, [1, 2, 0]] + [10, 20, 30]
    case = dict(reference=x.tolist(), target=y.tolist())
    y[-1] += [3, 4, 0]
    report = run_cohort([case, dict(reference=x.tolist(), target=y.tolist())])
    assert report["fit_count"] == 32 and report["unit"] == "mm"
    clean, changed = report["cases"]
    for key in ("rigid", "local"):
        assert clean[key]["max"] < 1e-9
        assert list(changed[key].values()) == pytest.approx([5] * 4)


def test_refusals(run_cohort):
    rng = np.random.default_rng(3)
    a = rng.uniform(-200, 200, (80, 3))
    bad = a + rng.uniform(-90, 90, a.shape)
    planar = a.copy()
    planar[:, 2] = 0
    cases = run_cohort(
        [
            dict(reference=x.tolist(), target=y.tolist())
            for x, y in [(planar, planar), (a, bad), (a, a)]
        ]
    )["cases"]
    assert [c["status"] for c in cases] == ["pose", "bound", "ok"]
    assert cases[0]["rigid"] is cases[1]["local"] is None
    assert cases[1]["rigid"]["mean"] > 0
    cases[1]["local"] = cases[1]["rigid"]
    assert not contract("motion.cohort").is_valid(
        dict(schema="fluctara.motion.cohort.v1", unit="mm", fit_count=32, cases=cases)
    )


@pytest.mark.parametrize("bad", [True, "4", float("nan"), float("inf"), 10001, None])
def test_reject_numeric_coercion(run_cohort, bad, capsys):
    x = np.arange(120).reshape(-1, 3).tolist()
    y = [row.copy() for row in x]
    y[-1][-1] = bad
    with pytest.raises(SystemExit):
        run_cohort([dict(reference=x, target=x), dict(reference=x, target=y)])
    assert capsys.readouterr().out == ""


def test_invalid_series(run_cohort):
    x = np.arange(120).reshape(-1, 3).tolist()
    for y in (x[:-1], x + [x[0]], x[:32], x[:-1] + [[1, 2]]):
        with pytest.raises(SystemExit):
            run_cohort([dict(reference=x, target=y)])
    with pytest.raises(SystemExit):
        run_cohort([dict(reference=x, target=x)], "cm")


def test_duplicate_member(tmp_path, monkeypatch, capsys):
    """An earlier unit declaration cannot be overwritten by another one."""
    path = tmp_path / "cohort.json"
    path.write_text('{"unit":"cm","unit":"mm","cases":[]}')
    monkeypatch.setattr(sys, "argv", ["validate_sensory_cohort.py", str(path)])
    with pytest.raises(SystemExit):
        main()
    streams = capsys.readouterr()
    assert not streams.out
    assert "Duplicate landmark document key" in streams.err


@pytest.mark.parametrize("variant", ["copy", "permuted", "reversed", "rematched"])
def test_repeated_case(run_cohort, capsys, variant):
    """One acquisition pair cannot count twice, even after reordering."""
    x = np.arange(120).reshape(-1, 3).tolist()
    y = (np.asarray(x) + 10).tolist()
    first = dict(reference=x, target=y)
    other = json.loads(json.dumps(first))
    if variant != "copy":
        other["reference"][0][0] = -0.0
        other["reference"].reverse()
        if variant != "rematched":
            other["target"].reverse()
        if variant == "reversed":
            other = dict(reference=other["target"], target=other["reference"])
    cases = [first, other]
    if variant == "copy":
        assert not contract("motion.pairs").is_valid(dict(unit="mm", cases=cases))
    with pytest.raises(SystemExit):
        run_cohort(cases)
    streams = capsys.readouterr()
    assert not streams.out
    assert "Repeated landmark clouds in cases 1 and 2" in streams.err


def test_unresolved_large_domain(run_cohort):
    """Do not allocate a grid spanning a large domain or report a partial certificate."""
    rng = np.random.default_rng(40)
    x = rng.uniform(-9000, 9000, (64, 3))
    y = x + rng.uniform(-60, 60, x.shape)
    case = run_cohort([dict(reference=x.tolist(), target=y.tolist())])["cases"][0]
    assert case["status"] == "bound"
    assert case["rigid"] and case["local"] is None
