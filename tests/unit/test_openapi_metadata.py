# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test OpenAPI Metadata
"""The generated OpenAPI document advertises real contact and licence terms.

A blank ``info`` block makes the published spec, the Swagger/ReDoc UIs, and any
generated SDK omit who owns the API and under what terms it may be used. These
tests pin the contact, the dual AGPL/commercial licence (an OpenAPI 3.1 SPDX
``identifier``), a substantive description, and that the document version tracks
the package version.
"""

from __future__ import annotations

from fastapi import FastAPI

from fluctara import __version__


def test_openapi_info_carries_contact(app: FastAPI) -> None:
    contact = app.openapi()["info"]["contact"]
    # Pydantic's URL type normalises the host with a trailing slash.
    assert contact["url"].rstrip("/") == "https://www.anulum.li"
    assert contact["email"] == "protoscience@anulum.li"
    assert contact["name"]


def test_openapi_info_carries_dual_license(app: FastAPI) -> None:
    license_info = app.openapi()["info"]["license"]
    assert license_info["identifier"] == "AGPL-3.0-or-later"
    assert "commercial" in license_info["name"].lower()
    # SPDX identifier and a url are mutually exclusive in OpenAPI 3.1.
    assert "url" not in license_info


def test_openapi_description_is_substantive(app: FastAPI) -> None:
    description = app.openapi()["info"]["description"]
    assert "SCPN" in description
    # Longer than the previous one-line placeholder, and free of marketing labels.
    assert len(description) > 80
    assert "consciousness-grade" not in description.lower()


def test_openapi_version_tracks_package(app: FastAPI) -> None:
    assert app.openapi()["info"]["version"] == __version__


def test_openapi_document_is_version_3_1(app: FastAPI) -> None:
    # The SPDX licence identifier requires the OpenAPI 3.1 document model.
    assert app.openapi()["openapi"].startswith("3.1")
