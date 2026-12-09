# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Init
"""Research data collection: consents, data points, session outcomes and self-reports.

:mod:`fluctara.datacollection.orm_store` is the one store. Given no database
session it keeps its records in memory, which is how the unit tests use it.
"""
