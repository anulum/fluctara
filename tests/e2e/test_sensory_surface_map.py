# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Offline anatomical review
"""Check both measurement directions on a local map without a web server."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import pytest
from scripts.compare_sensory_masks import compare, write_map

from tests.e2e.test_public_site_layout import public_page as public_page
from tests.e2e.test_public_site_layout import public_site_url as public_site_url

if TYPE_CHECKING:
    from collections.abc import Callable

    from playwright.sync_api import Page


@pytest.mark.parametrize("width", [375, 1320])
def test_local_surface_review(tmp_path: Path, public_page: Page, width: int) -> None:
    """A displaced extra component has a nonzero distance in only one direction."""
    from playwright.sync_api import expect

    ref = np.zeros((12, 12, 12), dtype=bool)
    ref[2:6, 2:6, 2:6] = True
    pred = ref.copy()
    pred[5, 8, 5] = True
    basis = np.diag([1, 2, 1, 1])
    organs = {}
    for name, other in (("Heart", ref), ("Liver", pred)):
        surfaces: dict[str, str] = {}
        metrics = compare(ref, other, basis, surfaces=surfaces)
        organs[name] = {"metrics": metrics, **surfaces}
    path = tmp_path / "review.html"
    write_map(path, {"basis": basis[:3, :3].tolist(), "organs": organs})
    browser = public_page.context.browser
    assert browser
    with browser.new_context(reduced_motion="reduce", offline=True) as context:
        page = context.new_page()
        page.set_viewport_size({"width": width, "height": 850})
        page.goto(path.as_uri())
        expect(page.locator("#title")).to_have_text("Pečeň")
        expect(page.locator("#distance")).to_have_text("6,00 mm")
        expect(page.locator("#coordinates")).to_contain_text("5 · 8 · 5")
        page.locator("#cutoff").fill("3")
        expect(page.locator("#count")).to_have_text("1 z 57 bodov")
        page.locator("#in").click()
        expect(page.locator("#ratio")).to_have_text("1,5×")
        page.locator("#direction").select_option("reference")
        expect(page.locator("#distance")).to_have_text("0,00 mm")
        expect(page.locator("#maximum")).to_have_text("6,00 mm")
        expect(page.locator("#count")).to_have_text("0 z 56 bodov")
        page.get_by_role("button", name="Srdce").click()
        expect(page.locator("#maximum")).to_have_text("0,00 mm")
        expect(page.locator("#count")).to_have_text("56 z 56 bodov")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_surface_review_import(tmp_path: Path, public_page: Page, public_site_url: str) -> None:
    """Import only the JSON block, reject broken point pairs and leave the sensor untouched."""
    import copy
    import json

    from playwright.sync_api import expect
    from scripts.build_sensory_review import viewer

    document = Path(__file__).resolve().parents[2] / "scripts/atlas/review.html"
    assert document.read_text(encoding="utf-8") == viewer()
    browser = public_page.context.browser
    assert browser is not None
    page = browser.new_page(reduced_motion="reduce", viewport={"width": 390, "height": 844})
    try:
        page.goto(public_site_url + "/sensory/")
        page.locator(".volume-toggle").click()
        selector = page.get_by_label("Inspect sensory site")
        selector.select_option("chest-ecg")
        with page.context.expect_page() as opened:
            page.get_by_role("button", name="Review CT surfaces").click()
        review = opened.value
        expect(review).to_have_url(public_site_url + "/human-holonomic-atlas/review.html")
        assert review.evaluate("window.opener === null")
        errors: list[str] = []
        requests: list[str] = []
        review.on("pageerror", lambda error: errors.append(str(error)))
        # The page may still ask for its fonts; from here on it works without the network.
        review.wait_for_load_state("load")
        review.evaluate("() => document.fonts.ready.then(() => true)")
        review.on("request", lambda request: requests.append(request.url))
        review.context.set_offline(True)
        ref = np.zeros((10, 10, 10), dtype=bool)
        ref[2:6, 2:6, 2:6] = True
        pred = ref.copy()
        pred[8, 5, 5] = True
        surfaces: dict[str, str] = {}
        metrics = compare(ref, pred, np.eye(4), surfaces=surfaces)
        organ = {"metrics": metrics, **surfaces}
        data = {"basis": np.eye(3).tolist(), "organs": {"Heart": organ}}
        path = tmp_path / "local.html"
        write_map(path, data)
        original = path.read_text(encoding="utf-8")
        path.write_text("<script>document.title='untrusted'</script>" + original, encoding="utf-8")
        expect(review.locator("#message")).to_contain_text("Synthetic example")
        expect(review.locator("#organs button")).to_have_text(["Heart", "Liver"])
        shown = review.locator("#distance").inner_text()
        assert shown != "0.00 mm"
        upload = review.get_by_label("Surface map HTML")
        upload.set_input_files(path)
        expect(review.locator("#distance")).to_have_text("3.00 mm")
        review.locator("#direction").select_option("reference")
        expect(review.locator("#distance")).to_have_text("0.00 mm")
        restore = review.get_by_role("button", name="Clear and restore example")
        restore.click()
        expect(review.locator("#organs button")).to_have_text(["Heart", "Liver"])
        expect(review.locator("#distance")).to_have_text(shown)
        expect(restore).to_be_hidden()
        ambiguous = original.replace('"Heart":', '"He\\u0061rt":null,"Heart":', 1)
        assert ambiguous != original
        for value in (ambiguous, "not a map", original + original):
            path.write_text(value, encoding="utf-8")
            upload.set_input_files(path)
            expect(review.locator("#message")).to_contain_text("Could not load")
            expect(review.locator("#review")).to_be_hidden()
        missing = copy.deepcopy(metrics)
        del missing["candidate_components"]
        for bad in [
            {**organ, "metrics": {**metrics, "hausdorff_mm": 12}},
            {**organ, "metrics": missing},
            {**organ, "metrics": {**metrics, "candidate_components": -1}},
            {**organ, "metrics": {**metrics, "reference_components": 1.5}},
            {**organ, "metrics": {**metrics, "reference_components": 57}},
            {**organ, "reference": " " + surfaces["reference"]},
            {**organ, "reference": "/////////////w=="},
        ]:
            block = json.dumps({**data, "organs": {"Heart": bad}})
            path.write_text(
                f'<script id="data" type="application/json">{block}</script>', encoding="utf-8"
            )
            upload.set_input_files(path)
            expect(review.locator("#message")).to_contain_text("Could not load")
            expect(review.locator("#review")).to_be_hidden()
        path.write_text(original, encoding="utf-8")
        upload.set_input_files(path)
        expect(review.locator("#distance")).to_have_text("3.00 mm")
        # Malformed bytes outside the data block would survive lossy decoding.
        path.write_bytes(b"<!--\xff-->" + original.encode())
        upload.set_input_files(path)
        expect(review.locator("#message")).to_contain_text("Could not load")
        expect(review.locator("#review")).to_be_hidden()
        # Quotes, backslashes and brackets in metadata must not create fake keys.
        note = json.dumps('{"basis": "quoted\\"} ][')
        for depth in (31, 32):
            value = "[" * depth + note + "]" * depth
            block = '{"note":' + value + "," + json.dumps(data)[1:]
            path.write_text(
                f'<script id="data" type="application/json">{block}</script>', encoding="utf-8"
            )
            upload.set_input_files(path)
            if depth == 31:
                expect(review.locator("#distance")).to_have_text("3.00 mm")
            else:
                expect(review.locator("#message")).to_contain_text("Could not load")
                expect(review.locator("#review")).to_be_hidden()
        assert "CT surface review" in review.title()
        assert not requests and not errors
        review.close()
        expect(selector).to_have_value("chest-ecg")
    finally:
        page.context.close()


def test_nifti_to_atlas_review(tmp_path: Path, public_page: Page, public_site_url: str) -> None:
    """Carry labelled NIfTI volumes through the offline command and the browser importer."""
    import json
    import subprocess
    import sys

    from playwright.sync_api import expect

    from tests.unit.sensory_contracts import contract

    nib = pytest.importorskip("nibabel")
    paths = [tmp_path / "source.nii", tmp_path / "candidate.nii.gz"]
    grid = np.array([[0, -2, 1, 420], [1, 0, 0, -20], [0, 0, 3, 5], [0, 0, 0, 1]])
    for offset, path in enumerate(paths):
        labels = np.zeros((10, 10, 10), dtype=np.uint8)
        labels[2, 3 + offset, 4] = 51
        labels[5, 6, 5 + offset] = 5
        image = nib.Nifti1Image(labels, grid)
        image.header.set_xyzt_units("mm")
        nib.save(image, path)

    script = Path(__file__).resolve().parents[2] / "scripts/compare_sensory_masks.py"
    output = tmp_path / "comparison.html"
    result = subprocess.run(
        [
            sys.executable,
            "-B",
            str(script),
            *map(str, paths),
            "--organ",
            "Heart",
            "--organ",
            "Liver",
            "--surface-map",
            str(output),
            "--require-distinct-masks",
            "--check-viewer-limits",
        ],
        check=True,
        capture_output=True,
        timeout=300,
    )
    assert not result.stderr
    report = json.loads(result.stdout)
    contract("sensory-mask-comparison").validate(report)
    html = output.read_text(encoding="utf-8")
    payload = json.loads(html.split('id="data" type="application/json">')[1].split("</script>")[0])
    contract("sensory-surface-map").validate(payload)
    assert {name: entry["metrics"] for name, entry in payload["organs"].items()} == report
    assert report["Liver"]["hausdorff_mm"] == pytest.approx(np.sqrt(10))
    assert report["Heart"]["hausdorff_mm"] == 2

    browser = public_page.context.browser
    assert browser is not None
    page = browser.new_page(reduced_motion="reduce")
    try:
        page.goto(public_site_url + "/human-holonomic-atlas/review.html")
        expect(page.locator("#message")).to_contain_text("Synthetic example")
        page.evaluate("() => document.fonts.ready.then(() => true)")
        requests: list[str] = []
        page.on("request", lambda request: requests.append(request.url))
        page.context.set_offline(True)
        upload = page.get_by_label("Surface map HTML")
        upload.set_input_files(output)
        expect(page.locator("#message")).to_be_empty()
        expect(page.locator("#title")).to_have_text("Liver")
        expect(page.locator("#distance")).to_have_text("3.16 mm")
        page.get_by_role("button", name="Heart", exact=True).click()
        expect(page.locator("#distance")).to_have_text("2.00 mm")
        expect(page.locator("#maximum")).to_have_text("2.00 mm")
        expect(page.locator("#dice")).to_have_text("0.000")

        # Vary only trailing HTML whitespace so a failed import isolates the byte limit.
        boundary = tmp_path / "boundary.html"
        limit = 48 * 1024 * 1024
        with boundary.open("wb") as stream:
            stream.write(output.read_bytes())
            block = b" " * 65536
            while stream.tell() < limit:
                stream.write(block[: limit - stream.tell()])
        assert boundary.stat().st_size == limit
        upload.set_input_files(boundary)
        expect(page.locator("#title")).to_have_text("Liver", timeout=120_000)
        expect(page.locator("#distance")).to_have_text("3.16 mm")
        with boundary.open("ab") as stream:
            stream.write(b" ")
        upload.set_input_files(boundary)
        expect(page.locator("#message")).to_contain_text("48 MiB")
        expect(page.locator("#review")).to_be_hidden()
        upload.set_input_files(output)
        expect(page.locator("#message")).to_be_empty()
        expect(page.locator("#review")).to_be_visible()
        expect(page.locator("#distance")).to_have_text("3.16 mm")
        assert not requests
    finally:
        page.context.close()


def test_registered_scan_calibration(
    tmp_path: Path, public_page: Page, public_site_url: str
) -> None:
    """A change inside the same skin must invalidate the old registered profile."""
    import gzip
    import hashlib
    import json
    import struct
    import subprocess
    import sys

    from playwright.sync_api import expect

    from fluctara.sensory_atlas import reference_pack
    from tests.unit.sensory_contracts import validate_report

    header, payload = reference_pack("body").split(b"\n", 1)
    skin = json.loads(header)["layers"][-1]
    assert skin["title"] == "Skin"
    packed = gzip.decompress(payload)
    end = len(packed) - 2 * skin["indices"]
    vertices = packed[end - 6 * skin["vertices"] : end]
    surface = tmp_path / "skin.obj"
    with surface.open("w", encoding="ascii") as stream:
        for x, y, z in struct.iter_unpack("<hhh", vertices):
            stream.write(f"v {x / 16} {-y / 16} {z / 16}\n")
        for a, b, c in struct.iter_unpack("<HHH", packed[end:]):
            stream.write(f"f {a + 1} {b + 1} {c + 1}\n")

    script = Path(__file__).resolve().parents[2] / "scripts/register_sensory_scan.py"
    organ = tmp_path / "heart.obj"
    scans = []
    for x in (11, 12):
        path = tmp_path / str(x) / "body.obj"
        path.parent.mkdir()
        organ.write_text(f"v {x} 0 0\nv 20 0 0\nv 10 20 0\nf 1 2 3\n")
        subprocess.run(
            [
                sys.executable,
                "-B",
                str(script),
                str(surface),
                str(path),
                "--check-viewer-frame",
                "--aligned",
                "--organ",
                f"Heart={organ}",
            ],
            check=True,
            timeout=300,
        )
        scans.append(path)
    first, second = scans
    assert first.read_bytes() != second.read_bytes()
    assert first.stat().st_size == second.stat().st_size
    assert (
        first.read_bytes().replace(b"v 11.00000 0.00000 0.00000\n", b"v 12.00000 0.00000 0.00000\n")
        == second.read_bytes()
    )

    browser = public_page.context.browser
    assert browser
    with browser.new_context(reduced_motion="reduce") as context:
        page = context.new_page()
        page.goto(public_site_url + "/sensory/")
        page.locator(".volume-toggle").click()
        scan = page.get_by_label("Body scan OBJ")
        profile = page.get_by_label("Calibration file")
        save = page.get_by_role("button", name="Save calibration")
        scan.set_input_files(first)
        page.get_by_text("1719 mm tall · OBJ units mm", exact=False).wait_for()
        page.context.set_offline(True)

        def export(path: Path) -> Path:
            with page.expect_download() as download:
                save.click()
            result = download.value.path()
            report = json.loads(result.read_bytes())
            validate_report("sensory-calibration", report)
            assert report["identity"] == ".".join(
                map(str, hashlib.sha256(path.read_bytes()).digest())
            )
            assert list(report["sites"]) == ["chest-ecg"]
            return result

        def switch(path: Path) -> None:
            previous = profile.element_handle()
            assert previous
            scan.set_input_files(path)
            page.wait_for_function("input => !input.isConnected", arg=previous)
            inspect_site()
            expect(page.get_by_role("button", name="Reset site")).to_be_disabled()
            save.click()
            page.get_by_text("Place a sensor first").wait_for()

        def inspect_site() -> None:
            page.get_by_label("Inspect sensory site").select_option("chest-ecg")
            page.get_by_role("button", name="Inspect depth").click()

        def place(key: str) -> None:
            page.locator(".volume-scene canvas").last.press(key)
            page.get_by_role("button", name="Place on skin").click()

        inspect_site()
        place("Shift+ArrowRight")
        original = export(first)
        # A failed replacement must leave the live placement and scan identity intact.
        incomplete = tmp_path / "partial.obj"
        incomplete.write_bytes(
            b"o FLUCTARA-Skin\nv -150 0 -150\nv 150 0 150\nv 0 1700 0\nf 1 2 3\n"
            b"o FLUCTARA-Heart\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 4 5 6\n"
        )
        scan.set_input_files(incomplete)
        expect(page.get_by_text("Missing surface bands", exact=False)).to_be_visible()
        expect(page.get_by_role("button", name="Reset site")).to_be_enabled()
        assert export(first).read_bytes() == original.read_bytes()
        switch(second)
        place("Shift+ArrowLeft")
        other = export(second)
        assert json.loads(original.read_bytes())["sites"] != json.loads(other.read_bytes())["sites"]
        profile.set_input_files(original)
        page.get_by_text("No changes", exact=False).wait_for()
        assert export(second).read_bytes() == other.read_bytes()
        switch(first)
        profile.set_input_files(original)
        page.get_by_text("Restored sites", exact=False).wait_for()
        assert export(first).read_bytes() == original.read_bytes()


def test_phase_replay_viewers(tmp_path: Path, public_page: Page, public_site_url: str) -> None:
    """Carry two synthetic target phases through replay to both Atlas viewers."""
    import json
    import subprocess
    import sys
    from itertools import product

    from playwright.sync_api import expect

    from tests.unit.sensory_contracts import validate_report

    nib = pytest.importorskip("nibabel")
    series = tmp_path / "series.json"
    reference = list(product([-10, 10], repeat=3)) + [(0, 0, 0), (0, 1, 2)]
    phases = {}
    grid = np.diag([-2.0, 3.0, 4.0, 1.0])
    grid[:3, 3] = [10, -12, -12]
    script = Path(__file__).resolve().parents[2] / "scripts/validate_sensory_motion.py"
    args = [
        sys.executable,
        "-B",
        str(script),
        str(series),
        "--label",
        "2",
        "--margin-mm",
        "3",
        "--hold-out",
        "9",
        "10",
        "--require-distinct-masks",
    ]
    for key, shift in (("10", 0), ("70", -2), ("50", 1)):
        points = [[x + 2 * shift, y, z] for x, y, z in reference]
        if shift:
            points[-1][1] += 4
        phases[key] = points
        voxels = np.zeros((10, 8, 6), dtype=np.uint8)
        voxels[: 4 + shift] = 2
        image = nib.Nifti1Image(voxels, grid)
        image.header.set_xyzt_units("mm")
        path = tmp_path / f"{key}.nii.gz"
        nib.save(image, path)
        args.extend(["--target" if shift else "--reference", f"{key}={path}"])
    series.write_text(
        json.dumps(dict(unit="mm", frame="common-xyz", reference="10", phases=phases))
    )

    def run(*options: str) -> bytes:
        return subprocess.run(
            [*args, *options], capture_output=True, check=True, timeout=300
        ).stdout

    receipt = tmp_path / "receipt.json"
    receipt.write_bytes(run("--record-run"))
    validate_report("motion.validation-receipt", json.loads(receipt.read_bytes()))
    report = tmp_path / "comparison.json"
    report.write_bytes(run("--verify-run", str(receipt)))
    validate_report("motion.validation", json.loads(report.read_bytes()))

    def check(page: Page) -> None:
        page.set_input_files("#file", report)
        expect(page.locator("#source")).to_contain_text("Local comparison · reference 10")
        expect(page.locator("#phase option")).to_have_text(["50", "70"])
        expect(page.locator("#edge")).to_contain_text("reaches the image edge")
        for phase, distance in (("50", "2.000 mm"), ("70", "4.000 mm")):
            page.select_option("#phase", phase)
            for metric in ("mean_mm", "hd95_mm"):
                page.select_option("#metric", metric)
                expect(page.locator("#chart strong")).to_have_text(
                    [distance, "0.000 mm", "0.000 mm"]
                )
            page.select_option("#metric", "held_out_mean_mm")
            expect(page.locator("#chart strong").last).to_have_text("2.000 mm")
            expect(page.locator("#sample")).to_contain_text("2 check points")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.set_input_files("#file", receipt)
        expect(page.locator("#message")).to_contain_text("Invalid comparison")
        expect(page.locator("#review")).to_be_hidden()
        expect(page.locator("#rows tr")).to_have_count(0)
        expect(page.locator("#chart strong")).to_have_count(0)
        page.set_input_files("#file", report)
        expect(page.locator("#phase")).to_have_value("50")
        expect(page.locator("#metric")).to_have_value("mean_mm")
        expect(page.locator("#review")).to_be_visible()

    _check_viewers(tmp_path, public_page, public_site_url, "validation", check)


def _check_viewers(
    tmp_path: Path,
    public_page: Page,
    public_site_url: str,
    name: str,
    check: Callable[[Page], None],
) -> None:
    """Disconnect before selecting any files, then repeat from the downloaded page."""
    browser = public_page.context.browser
    assert browser
    with browser.new_context(
        reduced_motion="reduce", viewport={"width": 375, "height": 820}
    ) as context:
        page = context.new_page()
        page.goto(public_site_url + f"/human-holonomic-atlas/{name}.html")
        with page.expect_download() as download:
            page.get_by_role("link", name="Save viewer offline").click()
        local = tmp_path / f"{name}.html"
        download.value.save_as(local)
        context.set_offline(True)
        requests: list[str] = []
        context.on(
            "request",
            lambda request: (
                requests.append(request.url)
                if request.url.startswith(("http:", "https:"))
                else None
            ),
        )
        for offline in (False, True):
            if offline:
                page.goto(local.as_uri())
            check(page)
        assert not requests


def test_frozen_cohort_viewers(tmp_path: Path, public_page: Page, public_site_url: str) -> None:
    """Keep equal weight per optical/MRI pair even with different numbers of checks."""
    import json
    import subprocess
    import sys
    from typing import Any

    from playwright.sync_api import expect

    from tests.unit.sensory_contracts import contract, validate_report

    root = Path(__file__).resolve().parents[2]
    path = tmp_path / "batch.json"
    receipt = tmp_path / "receipt.json"
    report = tmp_path / "report.json"
    cli = [sys.executable, "-B", str(root / "scripts/validate_sensory_cohort.py"), str(path)]
    rng = np.random.default_rng(73)
    cases: list[dict[str, Any]] = []
    for subject in (1, 2):
        fit = rng.uniform(-100, 100, (32, 3)).tolist()
        checks = [[0, 0, 500], [0, 0, -500]][:subject]
        cases.append(
            dict(
                reference=dict(subject=subject, acquisition=2 * subject, points=fit + checks),
                target=dict(subject=subject, acquisition=2 * subject + 1),
                fit_indices=list(range(32)),
            )
        )
    batch = dict(
        schema="fluctara.motion.plan.v1",
        unit="mm",
        reference_modality="optical",
        target_modality="mri",
        cases=cases,
    )
    contract("motion.plan").validate(batch)
    path.write_text(json.dumps(batch), encoding="utf-8")
    frozen = subprocess.run([*cli, "--freeze-plan"], capture_output=True, check=True, timeout=300)
    validate_report("motion.plan-receipt", json.loads(frozen.stdout))
    receipt.write_bytes(frozen.stdout)

    for case in cases:
        target = np.asarray(case["reference"]["points"]) + [5, -3, 8]
        target[-1, 1] += 2 if len(target) == 33 else 8
        case["target"]["points"] = target.tolist()
    batch["schema"] = "fluctara.motion.pairs.v2"
    contract("motion.pairs", version=2).validate(batch)
    path.write_text(json.dumps(batch), encoding="utf-8")
    verify = [*cli, "--require-plan", str(receipt)]
    run = tmp_path / "completed.json"
    recorded = subprocess.run(
        [*verify, "--record-run"], capture_output=True, check=True, timeout=300
    )
    validate_report("motion.cohort-receipt", json.loads(recorded.stdout))
    run.write_bytes(recorded.stdout)
    verify.extend(["--verify-run", str(run)])
    checked = subprocess.run(verify, capture_output=True, check=True, timeout=300)
    contract("motion.cohort", version=2).validate(json.loads(checked.stdout))
    report.write_bytes(checked.stdout)
    cases[1]["target"]["points"][-1][0] += 1
    path.write_text(json.dumps(batch), encoding="utf-8")
    changed = subprocess.run(verify, capture_output=True, check=False, timeout=300)
    assert changed.returncode == 2 and not changed.stdout
    assert b"does not match the recorded run" in changed.stderr
    cases[1]["target"]["points"][-1][0] -= 1
    cases[1]["reference"]["points"][-1][0] += 1
    path.write_text(json.dumps(batch), encoding="utf-8")
    drift = subprocess.run(verify, capture_output=True, check=False, timeout=300)
    assert drift.returncode == 2 and not drift.stdout
    assert b"does not match the frozen plan" in drift.stderr

    def check(page: Page) -> None:
        page.set_input_files("#file", report)
        expect(page.locator("#protocol")).to_contain_text("Optical → MRI")
        expect(page.locator("#protocol")).to_contain_text("Identity unverified")
        expect(page.locator("#matches")).to_have_text("3")
        expect(page.locator("#rows td:nth-child(2)")).to_have_text(["1", "2"])
        # Pair means (2, 4) and maxima (2, 8) for both registration methods.
        expect(page.locator("#chart strong")).to_have_text(["3.000 mm"] * 2)
        page.select_option("#metric", "max")
        expect(page.locator("#chart strong")).to_have_text(["5.000 mm"] * 2)
        for invalid in (receipt, run):
            page.set_input_files("#file", invalid)
            expect(page.locator("#message")).to_contain_text("Invalid cohort")
            expect(page.locator("#review")).to_be_hidden()
            expect(page.locator("#rows tr")).to_have_count(0)
            expect(page.locator("#chart strong")).to_have_count(0)
            page.set_input_files("#file", report)
            expect(page.locator("#metric")).to_have_value("mean")
            expect(page.locator("#chart strong")).to_have_text(["3.000 mm"] * 2)

    _check_viewers(tmp_path, public_page, public_site_url, "cohort", check)
