# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Schema registration order
"""Register mapped classes in the historical table order before the facade exports them."""

from importlib import import_module

from fluctara.db.orm.base import Base as Base

# SQLAlchemy records tables as each class is defined. The order is part of
# the schema fingerprint, independent of how a caller sorts its imports.
for _module in (
    "identity",
    "governance",
    "notifications",
    "organisations",
    "shared",
    "qualification",
    "programmes",
    "commerce",
    "questionnaires",
    "evidence",
    "operations",
    "personalisation",
    "history",
    "cosmic_lab",
    "research",
    "measure_qualification",
    "evidence_findings",
    "studio",
    "integration_identity",
    "user_statistics",
):
    import_module(f"fluctara.db.orm.{_module}")
