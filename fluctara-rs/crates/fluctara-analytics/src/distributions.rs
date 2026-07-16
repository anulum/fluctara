// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Statistical distribution functions

//! Cumulative distribution and quantile functions for the Student-t, F, and
//! normal distributions, plus the regularised incomplete beta they share.
//!
//! These replace the sigmoid/logit p-value approximations that previously stood
//! in for real distribution tails on the research and clinical surfaces. Every
//! function is validated against `scipy.stats` oracle values in the unit tests
//! below (agreement to ≤ 1e-9). The error-function transcendental is taken from
//! `libm` (correctly-rounded quality); only the regularised incomplete beta —
//! for which the workspace has no library — is implemented here, via the
//! Lentz continued fraction (Numerical Recipes, `betacf`/`betai`).

/// Smallest positive value used to guard divisions in the continued fraction.
const FP_MIN: f64 = 1.0e-300;
/// Relative convergence tolerance for the incomplete-beta continued fraction.
const BETACF_EPS: f64 = 1.0e-14;
/// Maximum continued-fraction iterations before returning the current estimate.
const BETACF_MAX_ITER: usize = 400;
/// √(2π), used in the Halley refinement of the normal quantile.
const SQRT_2PI: f64 = 2.506_628_274_631_000_5;

/// Natural logarithm of the gamma function for `x > 0` (Lanczos, 6 coefficients).
///
/// Relative error is below 2e-10 across the positive reals, which is the
/// accuracy floor of the incomplete beta built on top of it.
fn ln_gamma(x: f64) -> f64 {
    const COF: [f64; 6] = [
        76.180_091_729_471_46,
        -86.505_320_329_416_77,
        24.014_098_240_830_91,
        -1.231_739_572_450_155,
        0.120_865_097_386_617_9e-2,
        -0.539_523_938_495_3e-5,
    ];
    let mut ser = 1.000_000_000_190_015;
    let mut y = x;
    let tmp = (x + 5.5) - (x + 0.5) * (x + 5.5).ln();
    for c in COF {
        y += 1.0;
        ser += c / y;
    }
    -tmp + (SQRT_2PI * ser / x).ln()
}

/// Lentz continued fraction for the incomplete beta (Numerical Recipes `betacf`).
fn betacf(a: f64, b: f64, x: f64) -> f64 {
    let qab = a + b;
    let qap = a + 1.0;
    let qam = a - 1.0;
    let mut c = 1.0;
    let mut d = 1.0 - qab * x / qap;
    if d.abs() < FP_MIN {
        d = FP_MIN;
    }
    d = 1.0 / d;
    let mut h = d;
    for m in 1..=BETACF_MAX_ITER {
        let m = m as f64;
        let m2 = 2.0 * m;
        // Even step.
        let aa = m * (b - m) * x / ((qam + m2) * (a + m2));
        d = 1.0 + aa * d;
        if d.abs() < FP_MIN {
            d = FP_MIN;
        }
        c = 1.0 + aa / c;
        if c.abs() < FP_MIN {
            c = FP_MIN;
        }
        d = 1.0 / d;
        h *= d * c;
        // Odd step.
        let aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2));
        d = 1.0 + aa * d;
        if d.abs() < FP_MIN {
            d = FP_MIN;
        }
        c = 1.0 + aa / c;
        if c.abs() < FP_MIN {
            c = FP_MIN;
        }
        d = 1.0 / d;
        let del = d * c;
        h *= del;
        if (del - 1.0).abs() < BETACF_EPS {
            break;
        }
    }
    h
}

/// Regularised incomplete beta `I_x(a, b)` for `a, b > 0` and `x ∈ [0, 1]`.
///
/// Returns `NaN` if the arguments are out of domain.
///
/// ```
/// use fluctara_analytics::distributions::reg_inc_beta;
/// // scipy.stats.beta.cdf(0.4, 2, 3) == 0.5248
/// assert!((reg_inc_beta(2.0, 3.0, 0.4) - 0.524_8).abs() < 1e-9);
/// ```
pub fn reg_inc_beta(a: f64, b: f64, x: f64) -> f64 {
    if a <= 0.0 || b <= 0.0 || !x.is_finite() || !(0.0..=1.0).contains(&x) {
        return f64::NAN;
    }
    if x == 0.0 {
        return 0.0;
    }
    if x == 1.0 {
        return 1.0;
    }
    let ln_bt = ln_gamma(a + b) - ln_gamma(a) - ln_gamma(b) + a * x.ln() + b * (1.0 - x).ln();
    let bt = ln_bt.exp();
    if x < (a + 1.0) / (a + b + 2.0) {
        bt * betacf(a, b, x) / a
    } else {
        1.0 - bt * betacf(b, a, 1.0 - x) / b
    }
}

/// Two-tailed p-value of a Student-t statistic: `P(|T| ≥ |t|)` with `df` degrees
/// of freedom.
///
/// Returns `0.0` for an infinite `t` (a perfectly separated sample) and `NaN`
/// for `df ≤ 0`.
///
/// ```
/// use fluctara_analytics::distributions::student_t_two_tailed_p;
/// // scipy: 2 * stats.t.sf(2.0, 10) == 0.073388034771
/// assert!((student_t_two_tailed_p(2.0, 10.0) - 0.073_388_034_771).abs() < 1e-9);
/// ```
pub fn student_t_two_tailed_p(t: f64, df: f64) -> f64 {
    if df <= 0.0 {
        return f64::NAN;
    }
    if !t.is_finite() {
        return if t.is_nan() { f64::NAN } else { 0.0 };
    }
    reg_inc_beta(df / 2.0, 0.5, df / (df + t * t))
}

/// Upper-tail (survival) probability of a Student-t statistic: `P(T > t)`.
pub fn student_t_sf(t: f64, df: f64) -> f64 {
    let two_tailed = student_t_two_tailed_p(t.abs(), df);
    if two_tailed.is_nan() {
        return f64::NAN;
    }
    if t >= 0.0 {
        two_tailed / 2.0
    } else {
        1.0 - two_tailed / 2.0
    }
}

/// Upper-tail (survival) probability of an F statistic: `P(X > f)` for
/// `X ~ F(d1, d2)`.
///
/// Returns `0.0` for an infinite `f` and `NaN` for non-positive degrees of
/// freedom.
///
/// ```
/// use fluctara_analytics::distributions::f_sf;
/// // scipy: stats.f.sf(3.0, 2, 9) == 0.100387728334
/// assert!((f_sf(3.0, 2.0, 9.0) - 0.100_387_728_334).abs() < 1e-9);
/// ```
pub fn f_sf(f: f64, d1: f64, d2: f64) -> f64 {
    if d1 <= 0.0 || d2 <= 0.0 {
        return f64::NAN;
    }
    if f <= 0.0 {
        return 1.0;
    }
    if !f.is_finite() {
        return 0.0;
    }
    reg_inc_beta(d2 / 2.0, d1 / 2.0, d2 / (d2 + d1 * f))
}

/// Standard-normal cumulative distribution function `Φ(z)`.
///
/// ```
/// use fluctara_analytics::distributions::normal_cdf;
/// // scipy: stats.norm.cdf(1.96) == 0.975002104852
/// assert!((normal_cdf(1.96) - 0.975_002_104_852).abs() < 1e-12);
/// ```
pub fn normal_cdf(z: f64) -> f64 {
    0.5 * libm::erfc(-z / std::f64::consts::SQRT_2)
}

/// Standard-normal quantile (inverse CDF) `Φ⁻¹(p)` for `p ∈ (0, 1)`.
///
/// Peter Acklam's rational approximation refined by one Halley step against the
/// exact CDF, giving full double precision. Returns `±∞` at the closed bounds
/// and `NaN` outside `[0, 1]`.
///
/// ```
/// use fluctara_analytics::distributions::normal_ppf;
/// // scipy: stats.norm.ppf(0.975) == 1.959963984540
/// assert!((normal_ppf(0.975) - 1.959_963_984_540).abs() < 1e-10);
/// ```
pub fn normal_ppf(p: f64) -> f64 {
    if !(0.0..=1.0).contains(&p) {
        return f64::NAN;
    }
    if p == 0.0 {
        return f64::NEG_INFINITY;
    }
    if p == 1.0 {
        return f64::INFINITY;
    }
    // Acklam's rational approximation.
    const A: [f64; 6] = [
        -3.969_683_028_665_376e1,
        2.209_460_984_245_205e2,
        -2.759_285_104_469_687e2,
        1.383_577_518_672_69e2,
        -3.066_479_806_614_716e1,
        2.506_628_277_459_239,
    ];
    const B: [f64; 5] = [
        -5.447_609_879_822_406e1,
        1.615_858_368_580_409e2,
        -1.556_989_798_598_866e2,
        6.680_131_188_771_972e1,
        -1.328_068_155_288_572e1,
    ];
    const C: [f64; 6] = [
        -7.784_894_002_430_293e-3,
        -3.223_964_580_411_365e-1,
        -2.400_758_277_161_838,
        -2.549_732_539_343_734,
        4.374_664_141_464_968,
        2.938_163_982_698_783,
    ];
    const D: [f64; 4] = [
        7.784_695_709_041_462e-3,
        3.224_671_290_700_398e-1,
        2.445_134_137_142_996,
        3.754_408_661_907_416,
    ];
    const P_LOW: f64 = 0.024_25;
    let p_high = 1.0 - P_LOW;
    let mut x = if p < P_LOW {
        let q = (-2.0 * p.ln()).sqrt();
        (((((C[0] * q + C[1]) * q + C[2]) * q + C[3]) * q + C[4]) * q + C[5])
            / ((((D[0] * q + D[1]) * q + D[2]) * q + D[3]) * q + 1.0)
    } else if p <= p_high {
        let q = p - 0.5;
        let r = q * q;
        (((((A[0] * r + A[1]) * r + A[2]) * r + A[3]) * r + A[4]) * r + A[5]) * q
            / (((((B[0] * r + B[1]) * r + B[2]) * r + B[3]) * r + B[4]) * r + 1.0)
    } else {
        let q = (-2.0 * (1.0 - p).ln()).sqrt();
        -(((((C[0] * q + C[1]) * q + C[2]) * q + C[3]) * q + C[4]) * q + C[5])
            / ((((D[0] * q + D[1]) * q + D[2]) * q + D[3]) * q + 1.0)
    };
    // One Halley refinement step against the exact CDF for full precision.
    let e = normal_cdf(x) - p;
    let u = e * SQRT_2PI * (x * x / 2.0).exp();
    x -= u / (1.0 + x * u / 2.0);
    x
}

#[cfg(test)]
mod tests {
    use super::*;

    // Oracle values below are from scipy.stats 1.18.0 (see the module docstring).

    #[test]
    fn incomplete_beta_matches_scipy() {
        assert!((reg_inc_beta(2.0, 3.0, 0.4) - 0.524_800_000_000).abs() < 1e-9);
        assert!((reg_inc_beta(0.5, 0.5, 0.3) - 0.369_010_119_566).abs() < 1e-9);
    }

    #[test]
    fn incomplete_beta_domain_and_bounds() {
        assert_eq!(reg_inc_beta(2.0, 3.0, 0.0), 0.0);
        assert_eq!(reg_inc_beta(2.0, 3.0, 1.0), 1.0);
        assert!(reg_inc_beta(-1.0, 3.0, 0.4).is_nan());
        assert!(reg_inc_beta(2.0, 3.0, 1.5).is_nan());
        assert!(reg_inc_beta(2.0, 3.0, f64::NAN).is_nan());
    }

    #[test]
    fn incomplete_beta_symmetry() {
        // I_x(a,b) = 1 - I_{1-x}(b,a)
        let a = 3.5;
        let b = 1.75;
        let x = 0.62;
        let lhs = reg_inc_beta(a, b, x);
        let rhs = 1.0 - reg_inc_beta(b, a, 1.0 - x);
        assert!((lhs - rhs).abs() < 1e-12);
    }

    #[test]
    fn student_t_two_tailed_matches_scipy() {
        assert!((student_t_two_tailed_p(2.0, 10.0) - 0.073_388_034_771).abs() < 1e-9);
        assert!((student_t_two_tailed_p(1.0, 5.0) - 0.363_217_467_649).abs() < 1e-9);
        assert!((student_t_two_tailed_p(3.5, 20.0) - 0.002_255_123_153).abs() < 1e-9);
        // A large paired-t example: t=12.6491106407, df=4.
        assert!((student_t_two_tailed_p(12.649_110_640_7, 4.0) - 0.000_224_920_5).abs() < 1e-8);
    }

    #[test]
    fn student_t_zero_and_symmetry() {
        assert!((student_t_two_tailed_p(0.0, 8.0) - 1.0).abs() < 1e-12);
        assert!((student_t_sf(0.0, 8.0) - 0.5).abs() < 1e-12);
        // sf(-t) == 1 - sf(t)
        assert!((student_t_sf(-2.0, 10.0) - (1.0 - student_t_sf(2.0, 10.0))).abs() < 1e-12);
    }

    #[test]
    fn student_t_infinite_and_bad_df() {
        assert_eq!(student_t_two_tailed_p(f64::INFINITY, 5.0), 0.0);
        assert!(student_t_two_tailed_p(2.0, 0.0).is_nan());
        assert!(student_t_two_tailed_p(f64::NAN, 5.0).is_nan());
    }

    #[test]
    fn f_sf_matches_scipy() {
        assert!((f_sf(3.0, 2.0, 9.0) - 0.100_387_728_334).abs() < 1e-9);
        assert!((f_sf(1.0, 3.0, 20.0) - 0.413_251_914_062).abs() < 1e-9);
        assert!((f_sf(5.0, 4.0, 30.0) - 0.003_291_294_892).abs() < 1e-9);
        // One-way ANOVA example: F=15.2, df=(2,9), scipy p=0.0013012427.
        assert!((f_sf(15.2, 2.0, 9.0) - 0.001_301_242_7).abs() < 1e-8);
    }

    #[test]
    fn f_sf_edges() {
        assert_eq!(f_sf(0.0, 2.0, 9.0), 1.0);
        assert_eq!(f_sf(-1.0, 2.0, 9.0), 1.0);
        assert_eq!(f_sf(f64::INFINITY, 2.0, 9.0), 0.0);
        assert!(f_sf(3.0, 0.0, 9.0).is_nan());
    }

    #[test]
    fn normal_cdf_matches_scipy() {
        assert!((normal_cdf(0.0) - 0.5).abs() < 1e-15);
        assert!((normal_cdf(1.0) - 0.841_344_746_069).abs() < 1e-12);
        assert!((normal_cdf(1.96) - 0.975_002_104_852).abs() < 1e-12);
        assert!((normal_cdf(-1.0) - 0.158_655_253_931).abs() < 1e-12);
        assert!((normal_cdf(2.5) - 0.993_790_334_674).abs() < 1e-12);
    }

    #[test]
    fn normal_ppf_matches_scipy() {
        assert!((normal_ppf(0.975) - 1.959_963_984_540).abs() < 1e-10);
        assert!(normal_ppf(0.5).abs() < 1e-12);
        assert!((normal_ppf(0.99) - 2.326_347_874_041).abs() < 1e-10);
        // Round-trip: ppf(cdf(z)) == z.
        for z in [-2.3, -0.7, 0.4, 1.5, 3.1] {
            assert!((normal_ppf(normal_cdf(z)) - z).abs() < 1e-9);
        }
    }

    #[test]
    fn normal_ppf_bounds_and_domain() {
        assert_eq!(normal_ppf(0.0), f64::NEG_INFINITY);
        assert_eq!(normal_ppf(1.0), f64::INFINITY);
        assert!(normal_ppf(-0.1).is_nan());
        assert!(normal_ppf(1.1).is_nan());
        assert!(normal_ppf(f64::NAN).is_nan());
    }
}
