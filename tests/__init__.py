# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Tests package marker
"""Top-level tests package.

Exists so that ``tests.unit`` / ``tests.integration`` / ``tests.e2e`` resolve
to ONE canonical module name everywhere: the suite already imports helpers as
``from tests.unit._perf_budget import perf_budget``, and without this marker
mypy resolves the same file a second time as ``unit._perf_budget`` when the
sub-directories are passed on the command line (duplicate-module error).
"""
