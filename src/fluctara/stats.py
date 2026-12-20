# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Statistical distribution functions
"""Cumulative distribution and quantile functions for statistical inference.

Single source of truth for p-values and effect-size transforms across the
research and clinical surfaces. These replace the sigmoid/logit approximations
that previously stood in for real distribution tails — a logistic curve is not
the Student-t CDF, so the significance those endpoints reported was numerically
wrong.

The Rust path (``fluctara_engine``) is exact to double precision and is
validated against ``scipy.stats`` in ``fluctara_analytics::distributions``. When
the compiled extension is absent, the floor delegates to ``scipy.stats`` /
``scipy.special`` directly, so both backends return the same values.

Rust path: ``py_student_t_two_tailed_p``, ``py_student_t_sf``, ``py_f_sf``,
``py_normal_cdf``, ``py_normal_ppf``, ``py_reg_inc_beta``.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fluctara_engine import (
        py_f_sf as _rust_f_sf,
    )
    from fluctara_engine import (
        py_normal_cdf as _rust_normal_cdf,
    )
    from fluctara_engine import (
        py_normal_ppf as _rust_normal_ppf,
    )
    from fluctara_engine import (
        py_reg_inc_beta as _rust_reg_inc_beta,
    )
    from fluctara_engine import (
        py_student_t_sf as _rust_student_t_sf,
    )
    from fluctara_engine import (
        py_student_t_two_tailed_p as _rust_student_t_two_tailed_p,
    )
else:
    try:
        from fluctara_engine import (
            py_f_sf as _rust_f_sf,
        )
        from fluctara_engine import (
            py_normal_cdf as _rust_normal_cdf,
        )
        from fluctara_engine import (
            py_normal_ppf as _rust_normal_ppf,
        )
        from fluctara_engine import (
            py_reg_inc_beta as _rust_reg_inc_beta,
        )
        from fluctara_engine import (
            py_student_t_sf as _rust_student_t_sf,
        )
        from fluctara_engine import (
            py_student_t_two_tailed_p as _rust_student_t_two_tailed_p,
        )
    except ImportError:
        _rust_f_sf = None
        _rust_normal_cdf = None
        _rust_normal_ppf = None
        _rust_reg_inc_beta = None
        _rust_student_t_sf = None
        _rust_student_t_two_tailed_p = None

_HAS_RUST = _rust_f_sf is not None

__all__ = [
    "f_sf",
    "normal_cdf",
    "normal_ppf",
    "reg_inc_beta",
    "student_t_sf",
    "student_t_two_tailed_p",
]


def reg_inc_beta(a: float, b: float, x: float) -> float:
    """Regularised incomplete beta ``I_x(a, b)``.

    Parameters
    ----------
    a : float
        Positive shape parameters.
    b : float
        Positive shape parameters.
    x : float
        Upper limit in ``[0, 1]``.

    Returns
    -------
    float
        ``I_x(a, b)``, or ``nan`` if an argument is out of domain.
    """
    if _HAS_RUST:
        return float(_rust_reg_inc_beta(a, b, x))
    from scipy.special import betainc  # noqa: PLC0415 — floor import only when Rust absent

    if a <= 0.0 or b <= 0.0 or not (0.0 <= x <= 1.0):
        return math.nan
    return float(betainc(a, b, x))


def student_t_two_tailed_p(t: float, df: float) -> float:
    """Two-tailed p-value ``P(|T| >= |t|)`` for a Student-t statistic.

    Parameters
    ----------
    t : float
        Observed t-statistic. An infinite ``t`` (a perfectly separated sample)
        yields ``0.0``.
    df : float
        Degrees of freedom; ``df <= 0`` yields ``nan``.

    Returns
    -------
    float
        The two-tailed significance.
    """
    if _HAS_RUST:
        return float(_rust_student_t_two_tailed_p(t, df))
    if df <= 0.0:
        return math.nan
    if math.isnan(t):
        return math.nan
    if math.isinf(t):
        return 0.0
    from scipy import stats  # noqa: PLC0415 — floor import only when Rust absent

    return float(2.0 * stats.t.sf(abs(t), df))


def student_t_sf(t: float, df: float) -> float:
    """Upper-tail (survival) probability ``P(T > t)`` for a Student-t statistic.

    Parameters
    ----------
    t : float
        Observed t-statistic.
    df : float
        Degrees of freedom; ``df <= 0`` yields ``nan``.

    Returns
    -------
    float
        ``P(T > t)``.
    """
    if _HAS_RUST:
        return float(_rust_student_t_sf(t, df))
    if df <= 0.0:
        return math.nan
    from scipy import stats  # noqa: PLC0415 — floor import only when Rust absent

    return float(stats.t.sf(t, df))


def f_sf(f: float, d1: float, d2: float) -> float:
    """Upper-tail (survival) probability ``P(X > f)`` for ``X ~ F(d1, d2)``.

    Parameters
    ----------
    f : float
        Observed F-statistic. ``f <= 0`` yields ``1.0``; an infinite ``f``
        yields ``0.0``.
    d1 : float
        Numerator and denominator degrees of freedom; non-positive yields
        ``nan``.
    d2 : float
        Numerator and denominator degrees of freedom; non-positive yields
        ``nan``.

    Returns
    -------
    float
        ``P(X > f)``.
    """
    if _HAS_RUST:
        return float(_rust_f_sf(f, d1, d2))
    if d1 <= 0.0 or d2 <= 0.0:
        return math.nan
    if f <= 0.0:
        return 1.0
    if math.isinf(f):
        return 0.0
    from scipy import stats  # noqa: PLC0415 — floor import only when Rust absent

    return float(stats.f.sf(f, d1, d2))


def normal_cdf(z: float) -> float:
    """Standard-normal cumulative distribution function ``Φ(z)``.

    Parameters
    ----------
    z : float
        Standard score.

    Returns
    -------
    float
        ``Φ(z)``.
    """
    if _HAS_RUST:
        return float(_rust_normal_cdf(z))
    return 0.5 * math.erfc(-z / math.sqrt(2.0))


def normal_ppf(p: float) -> float:
    """Standard-normal quantile (inverse CDF) ``Φ⁻¹(p)``.

    Parameters
    ----------
    p : float
        Probability in ``[0, 1]``. The closed bounds yield ``∓inf``; values
        outside ``[0, 1]`` yield ``nan``.

    Returns
    -------
    float
        ``Φ⁻¹(p)``.
    """
    if _HAS_RUST:
        return float(_rust_normal_ppf(p))
    if math.isnan(p) or not (0.0 <= p <= 1.0):
        return math.nan
    if p == 0.0:
        return -math.inf
    if p == 1.0:
        return math.inf
    from scipy import stats  # noqa: PLC0415 — floor import only when Rust absent

    return float(stats.norm.ppf(p))
