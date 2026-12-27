# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — CT mask reports and local surface maps
"""Validate the offline producer and the examples shipped with the atlas."""

import base64
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from scripts.segment_sensory_ct import ORGANS

from tests.unit.sensory_contracts import contract

ROOT = Path(__file__).resolve().parents[2]
REPORT = "sensory-mask-comparison"
MAP = "sensory-surface-map"


def test_ct_mask_exports(tmp_path: Path) -> None:
    """Compare seven labels through the command and verify both directions of every link."""
    nib = pytest.importorskip("nibabel")
    pytest.importorskip("scipy.spatial")
    affine = np.diag([2, 3, 4, 1])
    volumes = []
    for offset in (0, 1):
        data = np.zeros((12, 12, 12), dtype=np.uint8)
        for index, label in enumerate(ORGANS.values(), 1):
            data[index, 1 : index + 1, 2 + offset] = label
        path = tmp_path / f"mask-{offset}.nii"
        image = nib.Nifti1Image(data, affine)
        image.header.set_xyzt_units("mm")
        nib.save(image, path)
        volumes.append(str(path))
    output = tmp_path / "review.html"
    command = [sys.executable, "-B", str(ROOT / "scripts/compare_sensory_masks.py"), *volumes]
    for name in ORGANS:
        command.extend(["--organ", name])
    result = subprocess.run(
        [*command, "--surface-map", str(output)], check=True, capture_output=True, timeout=120
    )
    report = json.loads(result.stdout)
    contract(REPORT).validate(report)
    html = output.read_text(encoding="utf-8")
    payload = json.loads(html.split('id="data" type="application/json">')[1].split("</script>")[0])
    contract(MAP).validate(payload)
    assert set(report) == set(payload["organs"]) == set(ORGANS)
    assert payload["basis"] == affine[:3, :3].tolist()
    records = np.dtype([("ijk", "<u2", 3), ("nearest", "<u4")])
    for count, name in enumerate(ORGANS, 1):
        pair = payload["organs"][name]
        assert pair["metrics"] == report[name]
        assert report[name]["hd95_mm"] == report[name]["hausdorff_mm"] == 4
        ref, pred = [
            np.frombuffer(base64.b64decode(pair[key], validate=True), dtype=records)
            for key in ("reference", "candidate")
        ]
        assert len(ref) == len(pred) == count
        for source, target in ((ref, pred), (pred, ref)):
            delta = source["ijk"].astype(float) - target["ijk"][source["nearest"]]
            np.testing.assert_array_equal(np.linalg.norm(delta @ affine[:3, :3].T, axis=1), 4)


def sample(path: str) -> dict[str, Any]:
    """Extract only the synthetic JSON example from a distributed viewer."""
    page = (ROOT / path).read_text(encoding="utf-8")
    result: dict[str, Any] = json.loads(page.split("const sample=")[1].split(";")[0])
    return result


def test_ct_viewer_examples() -> None:
    """Keep standalone, site and downloadable data aligned with both contracts."""
    payload = sample("scripts/atlas/review.html")
    assert payload == sample("docs/site/js/atlas-review.js")
    assert payload == sample("docs/site/human-holonomic-atlas/offline/review.html.txt")
    contract(MAP).validate(payload)
    report = {key: pair["metrics"] for key, pair in payload["organs"].items()}
    contract(REPORT).validate(report)
    assert not contract(REPORT).is_valid({})
    assert not contract(REPORT).is_valid(dict(report, Unknown=report["Heart"]))
    assert not contract(MAP).is_valid(dict(payload, patient_id="unexpected"))
    assert not contract(MAP).is_valid(dict(payload, basis=np.eye(4).tolist()))
    assert not contract(MAP).is_valid(dict(payload, organs={}))
    pair = payload["organs"]["Heart"]
    for invalid in ("", "!" * 40, "A" * 20, "A" * 40 + "\n", "A" * 13 + "B=="):
        assert not contract(MAP).is_valid(
            dict(payload, organs={"Heart": dict(pair, reference=invalid)})
        )


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("dice", 1.1),
        ("centroid_mm", -1),
        ("hd95_mm", None),
        ("hausdorff_mm", "1"),
        ("reference_components", 0),
        ("candidate_components", 1.5),
        ("patient_id", "unexpected"),
    ],
)
def test_ct_metrics_rejections(key: str, value: object) -> None:
    """Keep the same closed metric object in the summary and the private map."""
    payload = sample("scripts/atlas/review.html")
    metrics = payload["organs"]["Heart"]["metrics"]
    metrics[key] = value
    assert not contract(MAP).is_valid(payload)
    assert not contract(REPORT).is_valid({"Heart": metrics})
    del metrics[key]
    if key != "patient_id":
        assert not contract(MAP).is_valid(payload)
        assert not contract(REPORT).is_valid({"Heart": metrics})
