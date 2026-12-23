# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Tests of the synthetic examples in the atlas research tools
"""The examples come out of the real exporters, and the pages hold exactly these reports."""

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from scripts import build_atlas_examples as builder
from scripts.build_sensory_atlas import digest

from tests.unit.sensory_contracts import validate_report

PAGES = ("atlas/interior.html", "atlas/validation.html", "sensory_review.html")


@pytest.fixture(scope="module")
def made() -> dict[str, dict[str, Any]]:
    """Run the exporters once for the whole module."""
    return builder.examples()


@pytest.fixture
def pages(tmp_path: Path) -> Path:
    """Copy the page sources."""
    (tmp_path / "atlas").mkdir()
    for name in PAGES:
        shutil.copyfile(builder.HERE / name, tmp_path / name)
    return tmp_path


def _sample(page: Path) -> dict[str, Any]:
    """Read the example of a page."""
    text = page.read_text(encoding="utf-8")
    sample: dict[str, Any] = json.loads(text.split(builder.START)[1].split(builder.END)[0])
    return sample


def test_the_reports_keep_their_published_contracts(made: dict[str, dict[str, Any]]) -> None:
    """An example is a report of the current format, with both organs and both later phases."""
    interior, validation, surfaces = (made[name] for name in PAGES)
    validate_report("motion.surface", interior)
    validate_report("motion.validation", validation)
    assert set(interior["interior"]["layers"]) == set(surfaces["organs"]) == set(builder.ORGANS)
    assert set(validation["phases"]) == {"30", "60"}


def test_the_examples_have_something_to_show(made: dict[str, dict[str, Any]]) -> None:
    """Movement, volume change, extrapolation and a gap in both directions are all present."""
    interior, validation, surfaces = (made[name] for name in PAGES)
    for layer in interior["interior"]["layers"].values():
        assert 0 < layer["outside_fit_hull"] < layer["voxels"]
        assert layer["mean_shift_mm"] > 5
        assert layer["min_jacobian"] < 1 < layer["max_jacobian"]
    for phase in validation["phases"].values():
        means = [model["mean_mm"] for model in phase["models"].values()]
        assert means == sorted(means, reverse=True)
    for organ in surfaces["organs"].values():
        assert 0.5 < organ["metrics"]["dice"] < 1
        assert organ["metrics"]["hausdorff_mm"] > organ["metrics"]["hd95_mm"] > 0


def test_the_landmarks_follow_the_same_breath_as_the_masks() -> None:
    """Each later position leads back to its start, up to the reading error of 0.6 mm per axis."""
    phases = {key: np.array(rows) for key, rows in builder.landmarks()["phases"].items()}
    for phase, amount in builder.PHASES.items():
        back = builder.breath(phases[phase], amount) - phases["00"]
        assert np.abs(back).max() < 1.4
        assert (amount == 0) == (np.abs(phases[phase] - phases["00"]).max() == 0)


def test_the_pages_hold_the_examples(tmp_path: Path) -> None:
    """The script starts from its file, in any folder, and finds every shipped page up to date."""
    run = subprocess.run(
        [sys.executable, builder.__file__, "--check"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 0, run.stderr


def test_a_stale_example_is_reported_and_then_made_again(pages: Path) -> None:
    """The check writes nothing; the run restores the example and the hash of its script."""
    page = pages / "atlas/validation.html"
    shipped = page.read_text(encoding="utf-8")
    stale = shipped.replace('"margin_mm":10.0', '"margin_mm":11.0')
    stale = stale.replace(shipped.split("script-src '")[1][:51], digest("an older script"))
    page.write_text(stale, encoding="utf-8")
    with pytest.raises(SystemExit) as status:
        builder.main(["--pages", str(pages), "--check"])
    assert status.value.code == 2
    assert page.read_text(encoding="utf-8") == stale
    builder.main(["--pages", str(pages)])
    builder.main(["--pages", str(pages), "--check"])
    assert _sample(page)["margin_mm"] == 10.0
    restored = page.read_text(encoding="utf-8")
    script = restored.split("<script>")[1].split("</script>")[0]
    assert restored.count(f"script-src '{digest(script)}'") == 1
    assert (pages / PAGES[2]).read_bytes() == (builder.HERE / PAGES[2]).read_bytes()


def test_a_page_without_one_place_for_the_example_is_refused(pages: Path) -> None:
    """A page that lost a marker is left as it is."""
    page = pages / "sensory_review.html"
    text = page.read_text(encoding="utf-8").replace(builder.END, ";\n")
    page.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match="Expected one example in"):
        builder.main(["--pages", str(pages)])
    assert page.read_text(encoding="utf-8") == text


@pytest.mark.parametrize(
    ("found", "made", "same"),
    [
        ({"a": [1.0, "x"]}, {"a": [1.0 + 1e-13, "x"]}, True),
        ({"a": 1.0}, {"a": 1.0 + 1e-6}, False),
        ({"a": 1.0}, {"b": 1.0}, False),
        ([1, 2], [1, 2, 3], False),
        ([1, 2], {"a": 1}, False),
        (3, 4, False),
    ],
)
def test_only_the_last_digits_of_a_number_may_differ(found: Any, made: Any, same: bool) -> None:
    """Shapes, names, counts and texts are compared exactly."""
    assert builder.agrees(found, made) is same
