# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Paid audiovisual catalogue resolver tests
"""Input-custody, safety-screen and source-identity evidence for offer plans."""

from __future__ import annotations

from pathlib import Path
from typing import cast

import pytest
from tools import offer_video_catalogue as catalogue

from fluctara.cymatics import fields as cymatic_fields
from fluctara.cymatics import parameter_space
from tests.unit._programme_video_samples import json_roundtrip


def test_tool_json_and_screening_inputs_fail_with_operator_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    missing = tmp_path / "missing.json"
    monkeypatch.setattr(catalogue, "REPO", tmp_path)
    with pytest.raises(catalogue.OfferVideoError, match="missing"):
        catalogue.load_mapping(missing)
    invalid = tmp_path / "invalid.json"
    invalid.write_text("{", encoding="utf-8")
    with pytest.raises(catalogue.OfferVideoError, match="invalid JSON"):
        catalogue.load_mapping(invalid)
    array = tmp_path / "array.json"
    array.write_text("[]", encoding="utf-8")
    with pytest.raises(catalogue.OfferVideoError, match="object"):
        catalogue.load_mapping(array)


def test_plan_resolution_refuses_catalogue_release_and_screening_drift(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    offers = json_roundtrip(catalogue.load_mapping(catalogue.OFFERS_PATH))
    releases = json_roundtrip(catalogue.load_mapping(catalogue.AUDIO_MANIFEST_PATH))
    safety = json_roundtrip(catalogue.load_mapping(catalogue.SAFETY_REPORT_PATH))

    def documents(path: Path) -> dict[str, object]:
        if path == catalogue.OFFERS_PATH:
            return offers
        if path == catalogue.AUDIO_MANIFEST_PATH:
            return releases
        return safety

    monkeypatch.setattr(catalogue, "load_mapping", documents)
    offers["offers"] = "wrong"
    with pytest.raises(catalogue.OfferVideoError, match="list of objects"):
        catalogue.plans()


def test_plan_resolution_specific_faults(monkeypatch: pytest.MonkeyPatch) -> None:
    real_load = catalogue.load_mapping

    def run_with(
        offers: dict[str, object], releases: dict[str, object], safety: dict[str, object]
    ) -> None:
        monkeypatch.setattr(
            catalogue,
            "load_mapping",
            lambda path: (
                offers
                if path == catalogue.OFFERS_PATH
                else releases
                if path == catalogue.AUDIO_MANIFEST_PATH
                else safety
            ),
        )

    offers = json_roundtrip(real_load(catalogue.OFFERS_PATH))
    releases = json_roundtrip(real_load(catalogue.AUDIO_MANIFEST_PATH))
    safety = json_roundtrip(real_load(catalogue.SAFETY_REPORT_PATH))
    release_list = cast(list[dict[str, object]], releases["releases"])
    release_list.pop(0)
    run_with(offers, releases, safety)
    with pytest.raises(catalogue.OfferVideoError, match="no reviewed audio"):
        catalogue.plans()

    releases = json_roundtrip(real_load(catalogue.AUDIO_MANIFEST_PATH))
    cast(list[dict[str, object]], releases["releases"])[0]["template_id"] = "unknown"
    run_with(offers, releases, safety)
    with pytest.raises(catalogue.OfferVideoError, match="unknown audio template"):
        catalogue.plans()

    releases = json_roundtrip(real_load(catalogue.AUDIO_MANIFEST_PATH))
    cast(list[dict[str, object]], releases["releases"])[0]["slug"] = "extra"
    run_with(offers, releases, safety)
    with pytest.raises(catalogue.OfferVideoError, match="no reviewed audio"):
        catalogue.plans()

    releases = json_roundtrip(real_load(catalogue.AUDIO_MANIFEST_PATH))
    safety = {"figures": {}}
    run_with(offers, releases, safety)
    with pytest.raises(catalogue.OfferVideoError, match="no screening record"):
        catalogue.plans()

    safety = json_roundtrip(real_load(catalogue.SAFETY_REPORT_PATH))
    figures = cast(dict[str, dict[str, object]], safety["figures"])
    figures["spiral-right"]["points"] = []
    run_with(offers, releases, safety)
    with pytest.raises(catalogue.OfferVideoError, match="do not clear"):
        catalogue.plans()

    safety = json_roundtrip(real_load(catalogue.SAFETY_REPORT_PATH))
    run_with(offers, releases, safety)
    monkeypatch.setattr(
        parameter_space,
        "FIGURE_PARAMETER_SPACES",
        tuple(
            space
            for space in parameter_space.FIGURE_PARAMETER_SPACES
            if space.figure != "spiral-right"
        ),
    )
    with pytest.raises(catalogue.OfferVideoError, match="no unique parameter space"):
        catalogue.plans()


def test_plan_resolution_refuses_invalid_bound_constant_and_extra_release(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real_load = catalogue.load_mapping
    offers = json_roundtrip(real_load(catalogue.OFFERS_PATH))
    releases = json_roundtrip(real_load(catalogue.AUDIO_MANIFEST_PATH))
    safety = json_roundtrip(real_load(catalogue.SAFETY_REPORT_PATH))
    monkeypatch.setattr(
        catalogue,
        "load_mapping",
        lambda path: (
            offers
            if path == catalogue.OFFERS_PATH
            else releases
            if path == catalogue.AUDIO_MANIFEST_PATH
            else safety
        ),
    )
    monkeypatch.setattr(cymatic_fields, "SPIRAL_WIND", True)
    with pytest.raises(catalogue.OfferVideoError, match="invalid delivered constant"):
        catalogue.plans()
    monkeypatch.setattr(cymatic_fields, "SPIRAL_WIND", 14.0)
    release_list = cast(list[dict[str, object]], releases["releases"])
    extra = dict(release_list[0])
    extra["slug"] = "extra"
    release_list.append(extra)
    with pytest.raises(catalogue.OfferVideoError, match="different slugs"):
        catalogue.plans()


def test_renderer_sources_are_all_bound_by_digest() -> None:
    sources = catalogue.source_sha256s()
    assert set(sources) == set(catalogue.SOURCE_PATHS)
    assert all(len(digest) == 64 for digest in sources.values())
