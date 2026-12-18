# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wearables Compatibility Bridges
"""One in-process bridge per wearable provider behind the wearables compatibility service.

Each module owns one provider's records, state and operations.
:class:`fluctara.devices.wearables_compat.WearablesCompatibilityService` composes them.
It is also the one place that answers privacy rights requests and erasure across all of
them.
"""
