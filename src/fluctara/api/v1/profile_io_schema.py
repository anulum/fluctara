# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Profile Io Schema
"""Request models shared by the singular and plural profile export/import routers.

They import nothing from :mod:`fluctara.platform.profile_io`, so the plural router can keep
deferring that module until its first request.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

ProfileFormat = Literal["json", "portable"]
"""Plain JSON, or the JSON gzipped and URL-safe base64-encoded."""

ProfileImportMode = Literal["merge", "replace"]
"""Merge into the stored profile section by section, or replace it."""


class ExportRequest(BaseModel):
    """A client-supplied profile document to export; nothing is read or stored.

    The export route refuses a document nested deeper than ``MAX_PROFILE_DEPTH`` or holding
    ``NaN`` or an infinity with a fixed 422 detail (a validation error would echo the deep
    input back).
    """

    profile_data: dict[str, Any]
    format: ProfileFormat = "json"
    sections: list[str] | None = None


class ImportRequest(BaseModel):
    """A profile document to merge into the caller's stored profile.

    The profile it merges into is the caller's stored one; a client-supplied ``existing``
    profile, which the route took before 2026-11-24, is refused with 422 like any other
    unknown field.
    """

    model_config = ConfigDict(extra="forbid")

    data: str
    format: ProfileFormat = "json"
    mode: ProfileImportMode = "merge"
