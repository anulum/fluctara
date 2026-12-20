# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Distribution kernels for the Python runtime
"""SciPy distribution kernels for the public statistics functions."""

from scipy import special, stats

beta = special.betainc
student_tail = stats.t.sf
f_tail = stats.f.sf
normal_quantile = stats.norm.ppf
