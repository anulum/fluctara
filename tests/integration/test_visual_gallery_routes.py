# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Visual gallery public-route tests
"""Bind visual discovery to the live vocabulary through the public API."""

from __future__ import annotations

from typing import TYPE_CHECKING

from fluctara.visualization.vocabulary import (
    FIGURES,
    MODULATIONS,
    PROPOSED_FIGURES,
    SCHEMES,
    SaleState,
)

if TYPE_CHECKING:
    from fastapi.testclient import TestClient


def test_gallery_catalogue_projects_every_visual_definition(client: TestClient) -> None:
    """The API exposes every figure, scheme and modulation exactly once."""

    response = client.get("/api/v1/visual/catalogue")
    assert response.status_code == 200
    body = response.json()
    assert body["schema"] == "fluctara.visual-gallery.v1"
    assert body["implementation_version"]
    figures = body["figures"]
    assert [item["id"] for item in figures] == [item.name for item in FIGURES]
    assert [item["id"] for item in body["schemes"]] == [item.name for item in SCHEMES]
    assert [item["id"] for item in body["modulations"]] == [item.name for item in MODULATIONS]
    assert [item["id"] for item in body["proposed_figures"]] == [
        item.name for item in PROPOSED_FIGURES
    ]
    for source, projected in zip(FIGURES, figures, strict=True):
        assert projected["title"] == source.title
        assert projected["implementation"] == source.implementation
        assert projected["render_path"] == source.render_path.value
        assert projected["sale_state"] == source.sale_state.value
        assert projected["export_allowed"] is (source.sale_state is SaleState.DELIVERABLE)
        assert projected["note"] == source.note


def test_gallery_catalogue_never_promotes_gated_visuals_to_exports(client: TestClient) -> None:
    """Visual playback consent is not a sale or downloadable-file authority."""

    response = client.get("/api/v1/visual/catalogue")
    assert response.status_code == 200
    figures = response.json()["figures"]
    gated = [item for item in figures if item["sale_state"] != "deliverable"]
    assert gated
    assert all(item["export_allowed"] is False for item in gated)
    assert {item["id"] for item in gated} == {
        item.name for item in FIGURES if item.sale_state is not SaleState.DELIVERABLE
    }


def test_every_catalogue_figure_has_a_static_preview_from_its_renderer(client: TestClient) -> None:
    """The gallery never loads motion or a placeholder in place of a defined figure."""

    catalogue = client.get("/api/v1/visual/catalogue").json()
    for figure in catalogue["figures"]:
        response = client.get(f"/api/v1/visual/previews/{figure['id']}.svg")
        assert response.status_code == 200, figure["id"]
        assert response.headers["content-type"].startswith("image/svg+xml")
        assert f"Static sample: {figure['title']}" in response.text
        assert "<script" not in response.text
        assert "<animate" not in response.text
        if figure["category"] == "signal":
            assert '<polyline points="' in response.text
        elif figure["category"] == "artistic":
            assert '<path d="' in response.text
        else:
            assert "Motionless alternative to full-field flicker" in response.text
        assert client.get(f"/api/v1/visual/previews/{figure['id']}.svg").content == response.content

    missing = client.get("/api/v1/visual/previews/not-a-figure.svg")
    assert (missing.status_code, missing.json()) == (
        404,
        {"detail": "Unknown figure: not-a-figure is not a figure this system draws"},
    )
    changed_gate = client.get("/api/v1/visual/catalogue?export_allowed=true")
    assert changed_gate.status_code == 200
    assert changed_gate.json() == catalogue
    for proposal in catalogue["proposed_figures"]:
        assert client.get(f"/api/v1/visual/previews/{proposal['id']}.svg").status_code == 404
