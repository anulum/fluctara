# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Public reference metadata and carrier admission
"""Verify all published correspondences and palette stops over HTTP."""

from fastapi.testclient import TestClient

from fluctara.visualization.isoluminant import (
    relative_luminance_bt709,
    saturated_red_ratio,
    srgb_to_linear,
)


def test_reviewed_correspondences(client: TestClient) -> None:
    """Verify the entire layer assignment and both sides of midnight."""
    for root in ("/api/v1/atlas", "/api/v1/body-atlas"):
        chakras = client.get(f"{root}/chakras").json()["chakras"]
        assert len(chakras) == 7
        assert [n for c in chakras for n in c["scpn_layers"]] == list(range(1, 17))
        for c in chakras:
            assert c["evidence_class"] == "esoteric_tradition"
            for layer in c["scpn_layers"]:
                assert client.get(f"{root}/scpn-mapping/{layer}").json() == c
        windows = client.get(f"{root}/meridians").json()["meridians"]
        assert len(windows) == 12
        for row in windows:
            assert row["evidence_class"] == "cultural_tradition"
            for offset in (0, 1):
                hour = (row["peak_hour_start"] + offset) % 24
                assert client.get(f"{root}/active-meridian?hour={hour}").json() == row


def test_every_preset_has_audible_carriers_and_isoluminant_colours(client: TestClient) -> None:
    """Verify quantised sRGB itself, including the red fraction after rounding."""
    root = "/api/v1/vibrana"
    modes = client.get(f"{root}/modes").json()["modes"]
    assert len(modes) == 6
    for mode in modes:
        palette = client.get(f"{root}/colors/{mode}").json()
        assert palette["evidence_class"] == "esoteric_tradition"
        assert min(palette["audible_signal"]["carriers_hz"]) >= 20
        for stop in palette["isoluminant_colors"].values():
            linear = srgb_to_linear([v / 255 for v in bytes.fromhex(stop[1:])])
            assert abs(float(relative_luminance_bt709(linear)) - 0.18) < 0.005
            assert float(saturated_red_ratio(linear)) <= 0.72
    assert client.get(f"{root}/colors/invalid").status_code == 400
    assert client.get("/api/v1/lazarus/targets").json()["evidence_class"] == "esoteric_tradition"
