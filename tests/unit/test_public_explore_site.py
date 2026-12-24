# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Unit tests for the /explore/ annotated system directory generator
"""Verify live-count derivation, freshness checks, negative controls, and CLI."""

from __future__ import annotations

import json
import runpy
import shutil
import sys
from pathlib import Path

import pytest
from tools import public_explore_site as explore_mod
from tools.public_explore_site import (
    CANONICAL_URL,
    HTML_BYTE_BUDGET,
    LEGAL_STRIP_LINKS,
    ExploreSiteError,
    build,
    build_categories,
    check,
    load_live_counts,
    main,
    render,
    self_test,
    validate_rendered_html,
)

SITE = Path(__file__).resolve().parents[2] / "docs/site"


def _copy_site(tmp_path: Path) -> Path:
    dest = tmp_path / "site"
    shutil.copytree(SITE, dest)
    return dest


def test_committed_explore_page_matches_live_counts_and_structure() -> None:
    """Committed ``/explore/index.html`` matches live build counts with zero drift."""

    counts = load_live_counts(SITE)
    assert counts.interfaces == 20
    assert counts.loops == 5
    assert counts.total_devices == 67
    assert counts.hardware_devices == 65
    assert counts.simulated_devices == 2
    assert counts.programmes == 15
    assert counts.total_views == 12
    assert counts.audio_views == 3
    assert counts.plate_views == 8
    assert counts.stimulus_views == 1

    categories = build_categories(counts)
    assert [cat.slug for cat in categories] == [
        "how-it-works",
        "trust-and-evidence",
        "programmes-and-plans",
        "build",
        "about",
    ]
    assert LEGAL_STRIP_LINKS == (
        ("/accessibility.html", "Accessibility"),
        ("/privacy-policy.html", "Privacy policy"),
        ("/terms.html", "Terms"),
        ("/terms-of-sale/", "Terms of sale"),
        ("/statutory-rights/", "Statutory rights"),
    )

    assert check(SITE) == []
    assert self_test(SITE) == 4
    html = (SITE / "explore/index.html").read_text(encoding="utf-8")
    assert len(html.encode("utf-8")) <= HTML_BYTE_BUDGET
    assert f'<link rel="canonical" href="{CANONICAL_URL}">' in html
    assert "67 catalogued devices (65 hardware devices and 2 simulated)" in html
    assert "15 prepared programmes" in html
    assert "12 browser visual views: 3 audio-derived views, 8 labelled computed plate" in html
    assert 'href="/terms-of-sale/"' in html
    assert 'href="/statutory-rights/"' in html
    assert "future expansion slot" not in html.lower()


def test_load_live_counts_and_render_refuse_corrupted_inputs(tmp_path: Path) -> None:
    """Every missing or malformed live source fails closed with ``ExploreSiteError``."""

    site = _copy_site(tmp_path)
    sensory_js = site / "js/sensory-data.js"
    offers = tmp_path / "offers.json"
    offers.write_text('{"offers": [{"slug": "a"}]}', encoding="utf-8")

    # Missing sensory snapshot.
    sensory_js.unlink()
    with pytest.raises(ExploreSiteError, match="missing sensory snapshot"):
        load_live_counts(site, offers_path=offers)

    # Missing FLUCTARA_BODY_MAP marker.
    sensory_js.write_text("window.OTHER = {};", encoding="utf-8")
    with pytest.raises(ExploreSiteError, match="does not expose FLUCTARA_BODY_MAP"):
        load_live_counts(site, offers_path=offers)

    # Non-object JSON inside Object.freeze.
    sensory_js.write_text("window.FLUCTARA_BODY_MAP = Object.freeze([]);", encoding="utf-8")
    with pytest.raises(ExploreSiteError, match="does not expose FLUCTARA_BODY_MAP"):
        load_live_counts(site, offers_path=offers)

    # Bypass regex to test non-mapping JSON object branch directly.
    sensory_js.write_text("window.FLUCTARA_BODY_MAP = Object.freeze({});", encoding="utf-8")
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(json, "loads", lambda _s: [])
        with pytest.raises(ExploreSiteError, match="must be a JSON object"):
            load_live_counts(site, offers_path=offers)

    # Missing interfaces / loops / catalog_devices.
    for payload, expected in (
        ({"loops": [1], "catalog_devices": {"a": {}}}, "missing interfaces"),
        ({"interfaces": [1], "catalog_devices": {"a": {}}}, "missing loops"),
        ({"interfaces": [1], "loops": [1]}, "missing catalog_devices"),
    ):
        sensory_js.write_text(
            f"window.FLUCTARA_BODY_MAP = Object.freeze({json.dumps(payload)});",
            encoding="utf-8",
        )
        with pytest.raises(ExploreSiteError, match=expected):
            load_live_counts(site, offers_path=offers)

    # Valid sensory snapshot, invalid preview dialog HTML.
    shutil.copyfile(SITE / "js/sensory-data.js", sensory_js)
    with pytest.raises(ExploreSiteError, match="no data-preview-mode"):
        load_live_counts(site, offers_path=offers, preview_dialog_html="<div></div>")
    with pytest.raises(ExploreSiteError, match="view categories are incomplete"):
        load_live_counts(
            site,
            offers_path=offers,
            preview_dialog_html='<button data-preview-mode="lissajous"></button>',
        )

    # Invalid offers manifest shapes.
    offers.write_text("[]", encoding="utf-8")
    with pytest.raises(ExploreSiteError, match="build_offers.json must be a JSON object"):
        load_live_counts(site, offers_path=offers)
    offers.write_text('{"offers": []}', encoding="utf-8")
    with pytest.raises(ExploreSiteError, match="non-empty offers array"):
        load_live_counts(site, offers_path=offers)

    # Missing directory route target and missing legal strip target.
    (site / "developers/index.html").unlink()
    with pytest.raises(ExploreSiteError, match="missing directory target for '/developers/'"):
        render(site)
    shutil.copyfile(SITE / "developers/index.html", site / "developers/index.html")

    (site / "terms-of-sale/index.html").unlink()
    with pytest.raises(ExploreSiteError, match="missing legal strip target for '/terms-of-sale/'"):
        render(site)

    # validate_rendered_html boundary guard.
    with pytest.raises(ExploreSiteError, match="non-medical boundary"):
        validate_rendered_html("<main>ok</main>")


def test_build_check_drift_self_test_and_cli_entrypoint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Exercise build, check drift detection, self-test failure branches, and CLI."""

    site = _copy_site(tmp_path)
    target = site / "explore/index.html"
    target.unlink()

    assert check(site) == ["missing generated file: explore/index.html"]
    assert main(["--site", str(site), "--check"]) == 1
    assert main(["--site", str(site)]) == 0
    assert build(site) == target
    assert main(["--site", str(site), "--check"]) == 0
    assert main(["--site", str(site), "--self-test"]) == 0

    # Drift detection when committed bytes differ.
    target.write_text("drifted", encoding="utf-8")
    assert check(site) == ["explore/index.html differs from live build counts or template"]

    # Drift detection when live source fails validation during check.
    (site / "js/sensory-data.js").unlink()
    drift = check(site)
    assert len(drift) == 1 and "missing sensory snapshot" in drift[0]

    # Exercise self_test guard branches (wrong error message & unraised error).
    shutil.copyfile(SITE / "js/sensory-data.js", site / "js/sensory-data.js")
    build(site)

    real_validate = validate_rendered_html
    calls = {"n": 0}

    def _wrong_msg(html: str) -> None:
        calls["n"] += 1
        if calls["n"] == 1:
            real_validate(html)
            return
        raise ExploreSiteError("unexpected failure text")

    with monkeypatch.context() as mp:
        mp.setattr(explore_mod, "validate_rendered_html", _wrong_msg)
        with pytest.raises(ExploreSiteError, match="expected 'inline styles'"):
            self_test(site)

    with monkeypatch.context() as mp:
        mp.setattr(explore_mod, "validate_rendered_html", lambda _html: None)
        with pytest.raises(ExploreSiteError, match="expected ExploreSiteError"):
            self_test(site)

    # Exercise __main__ block cleanly.
    monkeypatch.setattr(sys, "argv", ["public_explore_site", "--site", str(site), "--check"])
    with pytest.raises(SystemExit) as exc_info:
        runpy.run_path(str(SITE.parents[1] / "tools/public_explore_site.py"), run_name="__main__")
    assert exc_info.value.code == 0
