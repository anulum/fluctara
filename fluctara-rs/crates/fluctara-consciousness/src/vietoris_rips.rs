// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Vietoris–Rips Persistent Homology (H0/H1)

//! Exact Vietoris–Rips persistence in degrees 0 and 1 over Z/2.
//!
//! H0 comes from Kruskal's algorithm: the finite bars are exactly the
//! minimum-spanning-tree edge weights (each merge of two components kills the
//! younger one, born at 0). H1 comes from the standard persistence column
//! reduction of the dimension-2 boundary matrix alone — by the clearing /
//! twist argument (Chen & Kerber 2011) its reduced pivots are precisely the
//! (edge, triangle) persistence pairs of the full filtration, and the pairing
//! is independent of the reduction order (pairing uniqueness, Cohen-Steiner,
//! Edelsbrunner & Harer). All C(n,3) triangles up to the full enclosing scale
//! are enumerated, so no H1 class is essential (the terminal complex is a
//! cone) and every positive edge is paired.
//!
//! Cost is O(n³) columns and the reduction fills in on loop-dense clouds, so
//! the practical envelope is small-n. Measured on this workstation (release
//! mode, dense circle — the worst case, one dominant class; two runs):
//! 0.05–0.2 s at n=50; ~1.8 s at n=100; ~13 s at n=150; ~32 s at n=200;
//! n=500 was killed after 14 CPU-minutes. Callers MUST bound their cloud —
//! the TCBO observer subsamples to its `subsample_max` (default 100). Local
//! timings are indicative, not a benchmark (see the ignored
//! `timing_probe_for_documented_sizes` test).

use std::time::Instant;

use serde::{Deserialize, Serialize};

/// Default point cap for live telemetry persistence passes (stays well below 5 ms).
pub const DEFAULT_LIVE_SUBSAMPLE_MAX: usize = 24;
/// Maximum allowed point cap accepted by budgeted live persistence queries.
pub const MAX_LIVE_SUBSAMPLE_MAX: usize = 100;
/// Default wall-clock budget per live topological telemetry tick in milliseconds.
pub const DEFAULT_TOPOLOGY_BUDGET_MS: f64 = 5.0;

/// One finite persistence bar: a feature born at `birth` dying at `death`.
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub struct PersistencePair {
    /// Filtration scale (a Euclidean distance) at which the feature appears.
    pub birth: f64,
    /// Filtration scale at which the feature disappears; at least `birth`.
    pub death: f64,
}

impl PersistencePair {
    /// Lifetime (persistence) of the bar.
    pub fn lifetime(&self) -> f64 {
        self.death - self.birth
    }
}

/// Serialisable persistence bar carrying explicit `birth`, `death`, and `lifetime`.
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub struct PersistenceBar {
    /// Filtration scale at which the topological feature appears.
    pub birth: f64,
    /// Filtration scale at which the feature disappears (`>= birth`).
    pub death: f64,
    /// Finite bar persistence (`death - birth`).
    pub lifetime: f64,
}

/// Finite bars of the Vietoris–Rips filtration in degrees 0 and 1.
///
/// `h0` holds the n−1 component merges (birth 0, death = MST edge weight;
/// the one essential component is not listed). `h1` holds the loops with
/// strictly positive lifetime, unsorted.
#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct PersistenceDiagram {
    /// Component merges: birth 0, death the merging minimum-spanning-tree edge weight.
    pub h0: Vec<PersistencePair>,
    /// Loops with strictly positive lifetime, in no particular order.
    pub h1: Vec<PersistencePair>,
}

/// Time-budgeted Vietoris–Rips H0/H1 barcode summary and scale-invariant `phi_e` proxy.
///
/// All quantities are mathematical topological summaries of the supplied point cloud.
/// They do not detect, measure, or certify consciousness or any biological state.
/// When `truncated_by_budget` is `true`, H0 component merges remain exact while all
/// H1-derived fields are withheld (`None`) and `h1_bars` is empty so partial triangle
/// reductions are never presented as completed loop telemetry.
#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct TopologicalSummary {
    /// Finite H0 component-merge bars sorted descending by lifetime.
    pub h0_bars: Vec<PersistenceBar>,
    /// Finite H1 loop bars sorted descending by lifetime (empty when `truncated_by_budget`).
    pub h1_bars: Vec<PersistenceBar>,
    /// Number of finite H0 bars.
    pub h0_count: usize,
    /// Number of finite H1 bars (`None` when truncated by budget).
    pub h1_count: Option<usize>,
    /// Sum of finite H0 bar lifetimes.
    pub h0_total_lifetime: f64,
    /// Sum of finite H1 bar lifetimes (`None` when truncated by budget).
    pub h1_total_lifetime: Option<f64>,
    /// Longest finite H1 bar lifetime (`Some(0.0)` when no loop exists; `None` when truncated).
    pub h1_max_lifetime: Option<f64>,
    /// Shannon persistent entropy of H0 lifetimes (nats).
    pub persistent_entropy_h0: f64,
    /// Shannon persistent entropy of H1 lifetimes in nats (`None` when truncated by budget).
    pub persistent_entropy_h1: Option<f64>,
    /// Shannon persistent entropy of the combined H0 + H1 barcode in nats (`None` when truncated).
    pub persistent_entropy_total: Option<f64>,
    /// Combined persistent entropy normalised to `[0, 1]` (`None` when truncated by budget).
    pub normalised_entropy_total: Option<f64>,
    /// Loop lifetime share `L1 / (L0 + L1)` in `[0, 1]` (`None` when truncated by budget).
    pub loop_dominance: Option<f64>,
    /// Scale-invariant topological complexity proxy `normalised_entropy_total * loop_dominance`
    /// in `[0, 1]` (`None` when truncated by budget).
    pub phi_e: Option<f64>,
    /// Point count evaluated after uniform strided subsampling.
    pub point_count: usize,
    /// Point count supplied by the caller before subsampling.
    pub original_point_count: usize,
    /// True when the supplied cloud exceeded `subsample_max` and was uniformly subsampled.
    pub subsampled: bool,
    /// Wall-clock budget requested for this computation in milliseconds.
    pub budget_ms: f64,
    /// Observed wall-clock duration in milliseconds.
    pub elapsed_ms: f64,
    /// True when computation finished without truncation and within `budget_ms`.
    pub within_budget: bool,
    /// True when triangle assembly or Z/2 reduction stopped early to respect `budget_ms`.
    pub truncated_by_budget: bool,
}

impl PersistenceDiagram {
    /// Longest H1 lifetime, `0.0` when no loop exists.
    pub fn h1_max_lifetime(&self) -> f64 {
        self.h1
            .iter()
            .map(PersistencePair::lifetime)
            .fold(0.0, f64::max)
    }
}

/// Overflow- and underflow-safe Euclidean distance between two points
/// (shorter dimension zero-padded).
fn distance(a: &[f64], b: &[f64]) -> f64 {
    let d = a.len().max(b.len());
    let mut max_abs = 0.0_f64;
    for k in 0..d {
        let av = a.get(k).copied().unwrap_or(0.0);
        let bv = b.get(k).copied().unwrap_or(0.0);
        let diff = (av - bv).abs();
        if diff.is_nan() {
            return f64::NAN;
        }
        if diff > max_abs {
            max_abs = diff;
        }
    }
    if max_abs == 0.0 || !max_abs.is_finite() {
        return max_abs;
    }
    let mut acc = 0.0_f64;
    for k in 0..d {
        let av = a.get(k).copied().unwrap_or(0.0);
        let bv = b.get(k).copied().unwrap_or(0.0);
        let scaled = (av - bv) / max_abs;
        acc += scaled * scaled;
    }
    max_abs * acc.sqrt()
}

/// Monotonic filtration maximum that propagates `NaN` rather than silently
/// dropping it via IEEE-754 `maxNum`.
#[inline]
fn filtration_max(a: f64, b: f64) -> f64 {
    if a.is_nan() || b.is_nan() {
        f64::NAN
    } else if a >= b {
        a
    } else {
        b
    }
}

/// Union-find with path halving; returns the root of `x`.
fn find(parent: &mut [usize], mut x: usize) -> usize {
    while parent[x] != x {
        parent[x] = parent[parent[x]];
        x = parent[x];
    }
    x
}

/// Canonicalise IEEE-754 negative zero (`-0.0`) to `+0.0`.
#[inline]
fn normalise_zero(v: f64) -> f64 {
    if v == 0.0 { 0.0 } else { v }
}

/// Check whether an optional `(start, budget_ms)` wall-clock deadline has expired.
#[inline]
fn budget_exceeded(budget: Option<(Instant, f64)>) -> bool {
    budget.is_some_and(|(start, limit_ms)| start.elapsed().as_secs_f64() * 1000.0 > limit_ms)
}

/// Shared Vietoris–Rips H0 (Kruskal) + H1 (dimension-2 Z/2 column reduction) core.
///
/// When `budget` is `Some((start, limit_ms))`, wall-clock time is checked periodically
/// during triangle assembly, before sorting, and during Z/2 reduction; exceeding the
/// budget stops H1 computation cleanly and returns `(diagram, true)` with exact H0 bars.
fn vietoris_rips_core(
    points: &[&[f64]],
    budget: Option<(Instant, f64)>,
) -> (PersistenceDiagram, bool) {
    let finite_points: Vec<&[f64]> = points
        .iter()
        .copied()
        .filter(|pt| pt.iter().all(|v| v.is_finite()))
        .collect();
    let n = finite_points.len();
    let mut diagram = PersistenceDiagram::default();
    if n < 2 {
        return (diagram, false);
    }

    // Edges sorted by (diameter, i, j): this index order IS the row order of
    // the dimension-2 boundary matrix (facets precede cofaces at equal
    // diameter because edges precede triangles by dimension).
    let mut edges: Vec<(f64, u32, u32)> = Vec::with_capacity(n * (n - 1) / 2);
    for i in 0..n {
        for j in (i + 1)..n {
            edges.push((
                distance(finite_points[i], finite_points[j]),
                i as u32,
                j as u32,
            ));
        }
    }
    edges.sort_by(|a, b| a.0.total_cmp(&b.0).then(a.1.cmp(&b.1)).then(a.2.cmp(&b.2)));

    // Map (i, j) -> sorted-edge index for triangle column assembly.
    let mut edge_index = vec![0u32; n * n];
    for (idx, &(_, i, j)) in edges.iter().enumerate() {
        edge_index[i as usize * n + j as usize] = idx as u32;
    }

    // H0: Kruskal — each merging edge is a finite bar [0, diam).
    let mut parent: Vec<usize> = (0..n).collect();
    for &(diam, i, j) in &edges {
        let (ri, rj) = (find(&mut parent, i as usize), find(&mut parent, j as usize));
        if ri != rj {
            parent[ri] = rj;
            diagram.h0.push(PersistencePair {
                birth: 0.0,
                death: normalise_zero(diam),
            });
        }
    }

    if n < 3 {
        return (diagram, false);
    }
    if budget_exceeded(budget) {
        return (diagram, true);
    }

    // Triangles sorted by (diameter, i, j, k); diameter = max of the three
    // edge lengths (clique/flag complex).
    let mut triangles: Vec<(f64, u32, u32, u32)> = Vec::with_capacity(n * (n - 1) * (n - 2) / 6);
    let mut built_count: usize = 0;
    for i in 0..n {
        for j in (i + 1)..n {
            let dij = edges[edge_index[i * n + j] as usize].0;
            for k in (j + 1)..n {
                if built_count & 255 == 0 && budget_exceeded(budget) {
                    return (diagram, true);
                }
                let dik = edges[edge_index[i * n + k] as usize].0;
                let djk = edges[edge_index[j * n + k] as usize].0;
                let tri_diam = filtration_max(filtration_max(dij, dik), djk);
                triangles.push((tri_diam, i as u32, j as u32, k as u32));
                built_count += 1;
            }
        }
    }
    if budget_exceeded(budget) {
        return (diagram, true);
    }
    triangles.sort_by(|a, b| {
        a.0.total_cmp(&b.0)
            .then(a.1.cmp(&b.1))
            .then(a.2.cmp(&b.2))
            .then(a.3.cmp(&b.3))
    });

    // Standard column reduction of the dimension-2 boundary matrix over Z/2.
    // Columns that reduce to zero are dropped (they are never reducers);
    // non-zero reduced columns are kept keyed by their pivot (largest edge
    // index), so memory stays bounded by the number of pairs, not by C(n,3).
    let mut pivot_of: Vec<i64> = vec![-1; edges.len()]; // edge idx -> stored column
    let mut stored: Vec<Vec<u32>> = Vec::new();
    for (tri_step, &(tri_diam, i, j, k)) in triangles.iter().enumerate() {
        if tri_step & 127 == 0 && budget_exceeded(budget) {
            return (diagram, true);
        }
        let mut column: Vec<u32> = vec![
            edge_index[i as usize * n + j as usize],
            edge_index[i as usize * n + k as usize],
            edge_index[j as usize * n + k as usize],
        ];
        column.sort_unstable();
        while let Some(&pivot) = column.last() {
            let owner = pivot_of[pivot as usize];
            if owner < 0 {
                // New pair (edge `pivot`, this triangle).
                let birth = edges[pivot as usize].0;
                if tri_diam > birth {
                    diagram.h1.push(PersistencePair {
                        birth: normalise_zero(birth),
                        death: normalise_zero(tri_diam),
                    });
                }
                pivot_of[pivot as usize] = stored.len() as i64;
                stored.push(column);
                break;
            }
            column = xor_columns(&column, &stored[owner as usize]);
        }
    }

    (diagram, false)
}

/// Exact Vietoris–Rips persistence (H0 + H1) of a Euclidean point cloud.
///
/// Points containing non-finite coordinates (`NaN` or `±Inf`) are ignored so
/// filtration monotonicity is always preserved. Fewer than two finite points
/// yield an empty diagram; two points a single H0 bar; H1 needs at least three.
/// Duplicate points are handled (zero-length bars in H0 are kept — a merge at
/// distance 0 is a real merge; zero-lifetime H1 pairs are diagonal points and
/// are dropped).
pub fn vietoris_rips_persistence(cloud: &[Vec<f64>]) -> PersistenceDiagram {
    let refs: Vec<&[f64]> = cloud.iter().map(Vec::as_slice).collect();
    vietoris_rips_core(&refs, None).0
}

/// Compute Shannon persistent entropy `(entropy_nats, normalised_entropy)` for positive lifetimes.
///
/// Only strictly positive finite lifetimes participate. Fewer than two positive bars
/// produce `(0.0, 0.0)` because a single-bar probability distribution has zero entropy.
pub fn persistent_entropy(lifetimes: &[f64]) -> (f64, f64) {
    let positive: Vec<f64> = lifetimes
        .iter()
        .copied()
        .filter(|&l| l.is_finite() && l > 0.0)
        .collect();
    if positive.len() <= 1 {
        return (0.0, 0.0);
    }
    let max_val = positive.iter().copied().fold(0.0_f64, f64::max);
    if !max_val.is_finite() || max_val <= 0.0 {
        return (0.0, 0.0);
    }
    let scaled_total: f64 = positive.iter().map(|&l| l / max_val).sum();
    if !scaled_total.is_finite() || scaled_total <= 0.0 {
        return (0.0, 0.0);
    }
    let mut entropy = 0.0;
    for &l in &positive {
        let p = (l / max_val) / scaled_total;
        if p > 0.0 {
            entropy -= p * p.ln();
        }
    }
    let max_entropy = (positive.len() as f64).ln();
    let normalised = if max_entropy > 0.0 {
        (entropy / max_entropy).clamp(0.0, 1.0)
    } else {
        0.0
    };
    (normalise_zero(entropy.max(0.0)), normalise_zero(normalised))
}

/// Compute a time-budgeted Vietoris–Rips H0/H1 barcode summary and scale-invariant `phi_e` proxy.
///
/// Clouds larger than `subsample_max` (defaulting to [`DEFAULT_LIVE_SUBSAMPLE_MAX`] when `0`,
/// capped at [`MAX_LIVE_SUBSAMPLE_MAX`]) are uniformly strided across the full cloud span.
/// Non-finite points are ignored. During triangle assembly and Z/2 reduction, elapsed wall-clock
/// time is checked periodically against `budget_ms`; if exceeded, reduction exits cleanly with
/// `truncated_by_budget = true`, `within_budget = false`, empty `h1_bars`, and `None` for all
/// H1-derived metrics so incomplete reductions are never rendered as real loop values.
pub fn vietoris_rips_summary_budgeted(
    cloud: &[Vec<f64>],
    subsample_max: usize,
    budget_ms: f64,
) -> TopologicalSummary {
    let start = Instant::now();
    let effective_budget = if budget_ms.is_finite() && budget_ms > 0.0 {
        budget_ms
    } else {
        DEFAULT_TOPOLOGY_BUDGET_MS
    };
    let effective_cap = if subsample_max == 0 {
        DEFAULT_LIVE_SUBSAMPLE_MAX
    } else {
        subsample_max.clamp(2, MAX_LIVE_SUBSAMPLE_MAX)
    };

    let finite_points: Vec<&[f64]> = cloud
        .iter()
        .filter(|pt| pt.iter().all(|v| v.is_finite()))
        .map(Vec::as_slice)
        .collect();
    let original_point_count = finite_points.len();
    let (sampled, subsampled): (Vec<&[f64]>, bool) = if original_point_count > effective_cap {
        let picks = (0..effective_cap)
            .map(|i| finite_points[(i * original_point_count) / effective_cap])
            .collect();
        (picks, true)
    } else {
        (finite_points, false)
    };

    let n = sampled.len();
    let (diagram, truncated_by_budget) =
        vietoris_rips_core(&sampled, Some((start, effective_budget)));

    let mut h0_bars: Vec<PersistenceBar> = diagram
        .h0
        .iter()
        .map(|p| PersistenceBar {
            birth: normalise_zero(p.birth),
            death: normalise_zero(p.death),
            lifetime: normalise_zero(p.lifetime()),
        })
        .collect();
    h0_bars.sort_by(|a, b| b.lifetime.total_cmp(&a.lifetime));

    let h0_lifetimes: Vec<f64> = h0_bars.iter().map(|b| b.lifetime).collect();
    let h0_total_lifetime = normalise_zero(h0_lifetimes.iter().sum());
    let (persistent_entropy_h0, _) = persistent_entropy(&h0_lifetimes);

    let (
        h1_bars,
        h1_count,
        h1_total_lifetime,
        h1_max_lifetime,
        persistent_entropy_h1,
        persistent_entropy_total,
        normalised_entropy_total,
        loop_dominance,
        phi_e,
    ) = if truncated_by_budget {
        (Vec::new(), None, None, None, None, None, None, None, None)
    } else {
        let mut h1_bars: Vec<PersistenceBar> = diagram
            .h1
            .iter()
            .map(|p| PersistenceBar {
                birth: normalise_zero(p.birth),
                death: normalise_zero(p.death),
                lifetime: normalise_zero(p.lifetime()),
            })
            .collect();
        h1_bars.sort_by(|a, b| b.lifetime.total_cmp(&a.lifetime));

        let h1_lifetimes: Vec<f64> = h1_bars.iter().map(|b| b.lifetime).collect();
        let mut combined_lifetimes = Vec::with_capacity(h0_lifetimes.len() + h1_lifetimes.len());
        combined_lifetimes.extend_from_slice(&h0_lifetimes);
        combined_lifetimes.extend_from_slice(&h1_lifetimes);

        let h1_total = normalise_zero(h1_lifetimes.iter().sum());
        let h1_max = normalise_zero(h1_bars.first().map_or(0.0, |b| b.lifetime));
        let (pe_h1, _) = persistent_entropy(&h1_lifetimes);
        let (pe_total, norm_pe_total) = persistent_entropy(&combined_lifetimes);

        let loop_dom = if h0_total_lifetime.is_finite() && h1_total.is_finite() {
            let scale = h0_total_lifetime.max(h1_total);
            if scale > 0.0 {
                let denom = (h0_total_lifetime / scale) + (h1_total / scale);
                normalise_zero(((h1_total / scale) / denom).clamp(0.0, 1.0))
            } else {
                0.0
            }
        } else {
            0.0
        };
        let phi = normalise_zero((norm_pe_total * loop_dom).clamp(0.0, 1.0));
        let count = h1_bars.len();
        (
            h1_bars,
            Some(count),
            Some(h1_total),
            Some(h1_max),
            Some(pe_h1),
            Some(pe_total),
            Some(norm_pe_total),
            Some(loop_dom),
            Some(phi),
        )
    };

    let elapsed_ms = normalise_zero(start.elapsed().as_secs_f64() * 1000.0);
    let within_budget = !truncated_by_budget && elapsed_ms <= effective_budget;

    TopologicalSummary {
        h0_count: h0_bars.len(),
        h1_count,
        h0_bars,
        h1_bars,
        h0_total_lifetime,
        h1_total_lifetime,
        h1_max_lifetime,
        persistent_entropy_h0,
        persistent_entropy_h1,
        persistent_entropy_total,
        normalised_entropy_total,
        loop_dominance,
        phi_e,
        point_count: n,
        original_point_count,
        subsampled,
        budget_ms: effective_budget,
        elapsed_ms,
        within_budget,
        truncated_by_budget,
    }
}

/// Symmetric difference of two sorted index columns (Z/2 addition).
fn xor_columns(a: &[u32], b: &[u32]) -> Vec<u32> {
    let mut out = Vec::with_capacity(a.len() + b.len());
    let (mut x, mut y) = (0, 0);
    while x < a.len() && y < b.len() {
        match a[x].cmp(&b[y]) {
            std::cmp::Ordering::Less => {
                out.push(a[x]);
                x += 1;
            }
            std::cmp::Ordering::Greater => {
                out.push(b[y]);
                y += 1;
            }
            std::cmp::Ordering::Equal => {
                x += 1;
                y += 1;
            }
        }
    }
    out.extend_from_slice(&a[x..]);
    out.extend_from_slice(&b[y..]);
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    fn circle(n: usize, radius: f64) -> Vec<Vec<f64>> {
        (0..n)
            .map(|i| {
                let a = 2.0 * std::f64::consts::PI * i as f64 / n as f64;
                vec![radius * a.cos(), radius * a.sin()]
            })
            .collect()
    }

    #[test]
    fn empty_and_singleton_clouds_have_empty_diagrams() {
        assert!(vietoris_rips_persistence(&[]).h0.is_empty());
        let one = vietoris_rips_persistence(&[vec![1.0, 2.0]]);
        assert!(one.h0.is_empty() && one.h1.is_empty());
    }

    #[test]
    fn two_points_give_one_h0_bar_and_no_h1() {
        let d = vietoris_rips_persistence(&[vec![0.0], vec![3.0]]);
        assert_eq!(d.h0.len(), 1);
        assert!((d.h0[0].death - 3.0).abs() < 1e-12);
        assert!(d.h1.is_empty());
        assert!(d.h1_max_lifetime().abs() < 1e-12);
    }

    #[test]
    fn unit_square_has_the_classic_h1_bar() {
        // Cycle closes with the fourth unit side (birth 1), dies when a
        // diagonal triangle fills it (death sqrt(2)).
        let square = vec![
            vec![0.0, 0.0],
            vec![1.0, 0.0],
            vec![1.0, 1.0],
            vec![0.0, 1.0],
        ];
        let d = vietoris_rips_persistence(&square);
        assert_eq!(d.h0.len(), 3);
        assert_eq!(d.h1.len(), 1);
        assert!((d.h1[0].birth - 1.0).abs() < 1e-12);
        assert!((d.h1[0].death - 2f64.sqrt()).abs() < 1e-12);
    }

    #[test]
    fn circle_loop_dies_at_sqrt3_times_radius() {
        // The Vietoris–Rips H1 class of a dense circle of radius r dies at
        // edge length sqrt(3)·r (inscribed equilateral triangle).
        let d = vietoris_rips_persistence(&circle(60, 2.0));
        let main =
            d.h1.iter()
                .cloned()
                .max_by(|a, b| a.lifetime().partial_cmp(&b.lifetime()).unwrap())
                .expect("circle must have an H1 bar");
        assert!(
            (main.death - 3f64.sqrt() * 2.0).abs() < 0.05,
            "death {}",
            main.death
        );
        // Birth = the sampling chord; far below the death for 60 points.
        assert!(main.birth < 0.3);
        assert!(d.h1_max_lifetime() > 3.0);
    }

    #[test]
    fn collinear_points_have_no_h1() {
        let line: Vec<Vec<f64>> = (0..12).map(|i| vec![i as f64, 0.0]).collect();
        let d = vietoris_rips_persistence(&line);
        assert_eq!(d.h0.len(), 11);
        assert!(d.h1.is_empty());
    }

    #[test]
    fn duplicate_points_merge_at_zero_without_h1_noise() {
        let d = vietoris_rips_persistence(&[vec![1.0, 1.0], vec![1.0, 1.0], vec![4.0, 1.0]]);
        assert_eq!(d.h0.len(), 2);
        assert!(d.h0.iter().any(|b| b.death.abs() < 1e-12));
        assert!(d.h1.is_empty());
    }

    #[test]
    fn two_clusters_show_the_gap_as_the_last_h0_death() {
        let mut cloud: Vec<Vec<f64>> = (0..5).map(|i| vec![0.01 * i as f64, 0.0]).collect();
        cloud.extend((0..5).map(|i| vec![10.0 + 0.01 * i as f64, 0.0]));
        let d = vietoris_rips_persistence(&cloud);
        let max_death = d.h0.iter().map(|b| b.death).fold(0.0, f64::max);
        assert!((max_death - 9.96).abs() < 1e-9, "gap death {max_death}");
    }

    #[test]
    fn h0_deaths_equal_mst_edge_weights() {
        // Independent MST oracle (Prim) against the Kruskal-derived bars.
        let cloud: Vec<Vec<f64>> = (0..9)
            .map(|i| vec![(i as f64 * 1.7).sin() * 3.0, (i as f64 * 0.9).cos() * 2.0])
            .collect();
        let n = cloud.len();
        let mut in_tree = vec![false; n];
        let mut best = vec![f64::INFINITY; n];
        in_tree[0] = true;
        for j in 1..n {
            best[j] = distance(&cloud[0], &cloud[j]);
        }
        let mut mst = Vec::new();
        for _ in 1..n {
            let (next, _) = best
                .iter()
                .enumerate()
                .filter(|(i, _)| !in_tree[*i])
                .min_by(|a, b| a.1.partial_cmp(b.1).unwrap())
                .unwrap();
            mst.push(best[next]);
            in_tree[next] = true;
            for j in 0..n {
                if !in_tree[j] {
                    best[j] = best[j].min(distance(&cloud[next], &cloud[j]));
                }
            }
        }
        let mut deaths: Vec<f64> = vietoris_rips_persistence(&cloud)
            .h0
            .iter()
            .map(|b| b.death)
            .collect();
        mst.sort_by(|a, b| a.partial_cmp(b).unwrap());
        deaths.sort_by(|a, b| a.partial_cmp(b).unwrap());
        assert_eq!(deaths.len(), mst.len());
        for (d, m) in deaths.iter().zip(mst.iter()) {
            assert!((d - m).abs() < 1e-12);
        }
    }

    /// Textbook full-matrix reduction (all dimensions, one global filtration
    /// order) — an independent oracle for the standalone-∂₂ implementation.
    fn h1_pairs_full_reduction(cloud: &[Vec<f64>]) -> Vec<(f64, f64)> {
        let n = cloud.len();
        // Simplices: (diam, dim, vertices) sorted by (diam, dim, verts).
        let mut simplices: Vec<(f64, usize, Vec<usize>)> = Vec::new();
        for i in 0..n {
            simplices.push((0.0, 0, vec![i]));
        }
        for i in 0..n {
            for j in (i + 1)..n {
                simplices.push((distance(&cloud[i], &cloud[j]), 1, vec![i, j]));
            }
        }
        for i in 0..n {
            for j in (i + 1)..n {
                for k in (j + 1)..n {
                    let d = distance(&cloud[i], &cloud[j])
                        .max(distance(&cloud[i], &cloud[k]))
                        .max(distance(&cloud[j], &cloud[k]));
                    simplices.push((d, 2, vec![i, j, k]));
                }
            }
        }
        simplices.sort_by(|a, b| {
            a.0.partial_cmp(&b.0)
                .unwrap()
                .then(a.1.cmp(&b.1))
                .then(a.2.cmp(&b.2))
        });
        let index_of =
            |verts: &[usize]| -> usize { simplices.iter().position(|s| s.2 == verts).unwrap() };
        // Boundary columns over the global order.
        let mut columns: Vec<Vec<usize>> = Vec::with_capacity(simplices.len());
        for (_, dim, verts) in &simplices {
            let mut col = Vec::new();
            if *dim >= 1 {
                for drop in 0..verts.len() {
                    let mut face = verts.clone();
                    face.remove(drop);
                    col.push(index_of(&face));
                }
                col.sort_unstable();
            }
            columns.push(col);
        }
        // Standard reduction.
        let mut low_owner: Vec<i64> = vec![-1; simplices.len()];
        let mut pairs: Vec<(usize, usize)> = Vec::new();
        for idx in 0..columns.len() {
            while let Some(&low) = columns[idx].last() {
                let owner = low_owner[low];
                if owner < 0 {
                    low_owner[low] = idx as i64;
                    pairs.push((low, idx));
                    break;
                }
                let merged: Vec<usize> = {
                    let (a, b) = (&columns[idx], &columns[owner as usize]);
                    let mut out = Vec::new();
                    let (mut x, mut y) = (0, 0);
                    while x < a.len() && y < b.len() {
                        match a[x].cmp(&b[y]) {
                            std::cmp::Ordering::Less => {
                                out.push(a[x]);
                                x += 1;
                            }
                            std::cmp::Ordering::Greater => {
                                out.push(b[y]);
                                y += 1;
                            }
                            std::cmp::Ordering::Equal => {
                                x += 1;
                                y += 1;
                            }
                        }
                    }
                    out.extend_from_slice(&a[x..]);
                    out.extend_from_slice(&b[y..]);
                    out
                };
                columns[idx] = merged;
            }
        }
        // H1 pairs = (edge birth, triangle death) with positive lifetime.
        let mut out = Vec::new();
        for (birth_idx, death_idx) in pairs {
            if simplices[birth_idx].1 == 1 && simplices[death_idx].1 == 2 {
                let (b, d) = (simplices[birth_idx].0, simplices[death_idx].0);
                if d > b {
                    out.push((b, d));
                }
            }
        }
        out.sort_by(|a, b| a.partial_cmp(b).unwrap());
        out
    }

    #[test]
    fn matches_full_matrix_reduction_on_random_clouds() {
        // Deterministic pseudo-random clouds (LCG) — no external RNG crate.
        let mut seed: u64 = 0x5DEECE66D;
        let mut next = move || {
            seed = seed
                .wrapping_mul(6364136223846793005)
                .wrapping_add(1442695040888963407);
            ((seed >> 33) as f64) / (u32::MAX as f64)
        };
        for trial in 0..6 {
            let n = 5 + trial;
            let cloud: Vec<Vec<f64>> = (0..n)
                .map(|_| vec![next() * 4.0, next() * 4.0, next() * 4.0])
                .collect();
            let mut fast: Vec<(f64, f64)> = vietoris_rips_persistence(&cloud)
                .h1
                .iter()
                .map(|p| (p.birth, p.death))
                .collect();
            fast.sort_by(|a, b| a.partial_cmp(b).unwrap());
            let oracle = h1_pairs_full_reduction(&cloud);
            assert_eq!(fast.len(), oracle.len(), "H1 count mismatch (n={n})");
            for ((fb, fd), (ob, od)) in fast.iter().zip(oracle.iter()) {
                assert!((fb - ob).abs() < 1e-12 && (fd - od).abs() < 1e-12);
            }
        }
    }

    #[test]
    #[ignore = "manual timing probe: cargo test -p fluctara-consciousness --release -- --ignored --nocapture"]
    fn timing_probe_for_documented_sizes() {
        // Not a benchmark suite — a manual probe for the O(n³) cost claims in
        // the module docs. Generous bound only; run in release mode.
        for n in [50usize, 100, 150] {
            let cloud = circle(n, 1.0);
            let start = std::time::Instant::now();
            let d = vietoris_rips_persistence(&cloud);
            let elapsed = start.elapsed();
            println!("n={n}: h1_bars={} elapsed={elapsed:?}", d.h1.len());
            assert!(elapsed.as_secs() < 60, "n={n} took {elapsed:?}");
        }
    }

    #[test]
    fn annulus_beats_disc_noise_in_h1_lifetime() {
        // The gate's discriminative claim: a loop-shaped attractor produces a
        // dominant H1 bar; a filled blob produces only short noise bars.
        let ring = circle(40, 1.0);
        let mut seed: u64 = 42;
        let mut next = move || {
            seed = seed
                .wrapping_mul(6364136223846793005)
                .wrapping_add(1442695040888963407);
            ((seed >> 33) as f64) / (u32::MAX as f64)
        };
        let blob: Vec<Vec<f64>> = (0..40)
            .map(|_| {
                let r = next().sqrt();
                let a = next() * 2.0 * std::f64::consts::PI;
                vec![r * a.cos(), r * a.sin()]
            })
            .collect();
        let ring_h1 = vietoris_rips_persistence(&ring).h1_max_lifetime();
        let blob_h1 = vietoris_rips_persistence(&blob).h1_max_lifetime();
        assert!(
            ring_h1 > 4.0 * blob_h1,
            "ring {ring_h1} should dominate blob {blob_h1}"
        );
    }

    #[test]
    fn circle_vs_cluster_summary_distinguishes_h1_and_phi_e() {
        // Generous budget so correctness tests never flake under host load;
        // the <= 5 ms timing envelope is verified separately in Criterion benchmarks.
        let generous_budget = 60_000.0;
        let ring = circle(24, 1.0);
        let ring_sum = vietoris_rips_summary_budgeted(&ring, 24, generous_budget);
        assert_eq!(ring_sum.h0_count, 23);
        assert_eq!(ring_sum.h1_count, Some(1));
        let expected_birth = 2.0 * (std::f64::consts::PI / 24.0).sin();
        let expected_death = 3.0_f64.sqrt();
        let ring_max = ring_sum.h1_max_lifetime.expect("non-truncated H1 max");
        assert!(
            (ring_max - (expected_death - expected_birth)).abs() < 1e-9,
            "unexpected ring lifetime {ring_max}"
        );
        let ring_phi = ring_sum.phi_e.expect("non-truncated phi_e");
        assert!(ring_phi > 0.1, "ring phi_e={ring_phi}");
        assert!(ring_phi <= 1.0);
        assert!(!ring_sum.truncated_by_budget);

        // Collinear cluster has zero 1-cycles -> h1_count == Some(0) and positive +0.0 (never -0.0).
        let cluster: Vec<Vec<f64>> = (0..24).map(|i| vec![i as f64 * 0.05, 0.0]).collect();
        let cl_sum = vietoris_rips_summary_budgeted(&cluster, 24, generous_budget);
        assert_eq!(cl_sum.h0_count, 23);
        assert_eq!(cl_sum.h1_count, Some(0));
        assert_eq!(cl_sum.h1_max_lifetime, Some(0.0));
        assert_eq!(cl_sum.phi_e, Some(0.0));
        assert_eq!(cl_sum.loop_dominance, Some(0.0));
        assert!(!cl_sum.phi_e.unwrap().is_sign_negative());
        assert!(!cl_sum.loop_dominance.unwrap().is_sign_negative());
    }

    #[test]
    fn phi_e_is_strictly_scale_invariant() {
        let unit = circle(24, 1.0);
        let scaled = circle(24, 10.0);
        let s1 = vietoris_rips_summary_budgeted(&unit, 24, 60_000.0);
        let s2 = vietoris_rips_summary_budgeted(&scaled, 24, 60_000.0);
        assert!((s1.phi_e.unwrap() - s2.phi_e.unwrap()).abs() < 1e-12);
        assert!(
            (s1.normalised_entropy_total.unwrap() - s2.normalised_entropy_total.unwrap()).abs()
                < 1e-12
        );
        assert!((s1.loop_dominance.unwrap() - s2.loop_dominance.unwrap()).abs() < 1e-12);
    }

    #[test]
    fn budgeted_summary_subsamples_large_clouds_and_withholds_h1_when_truncated() {
        let large = circle(200, 1.0);
        let summary = vietoris_rips_summary_budgeted(&large, 24, 60_000.0);
        assert_eq!(summary.original_point_count, 200);
        assert_eq!(summary.point_count, 24);
        assert!(summary.subsampled);
        assert_eq!(summary.h1_count, Some(1));
        assert!(!summary.truncated_by_budget);

        // Deterministically expired 1e-9 ms budget truncates during triangle assembly/reduction
        // and withholds all H1-derived metrics as None rather than reporting partial 0/-0.0.
        let tight = vietoris_rips_summary_budgeted(&circle(32, 1.0), 32, 1e-9);
        assert!(tight.truncated_by_budget);
        assert!(!tight.within_budget);
        assert_eq!(tight.h0_count, 31);
        assert!(tight.h1_bars.is_empty());
        assert!(tight.h1_count.is_none());
        assert!(tight.h1_total_lifetime.is_none());
        assert!(tight.h1_max_lifetime.is_none());
        assert!(tight.persistent_entropy_h1.is_none());
        assert!(tight.persistent_entropy_total.is_none());
        assert!(tight.normalised_entropy_total.is_none());
        assert!(tight.loop_dominance.is_none());
        assert!(tight.phi_e.is_none());
        assert!(!tight.h0_total_lifetime.is_sign_negative());
        assert!(!tight.persistent_entropy_h0.is_sign_negative());
    }

    #[test]
    fn nonfinite_points_are_filtered_without_inverting_filtration() {
        let cloud = vec![
            vec![0.0, 0.0],
            vec![1.0, 0.0],
            vec![1.0, 1.0],
            vec![0.0, 1.0],
            vec![f64::NAN, 0.5],
            vec![f64::INFINITY, -0.5],
            vec![0.5, f64::NEG_INFINITY],
        ];
        let d = vietoris_rips_persistence(&cloud);
        assert_eq!(d.h0.len(), 3, "only the 4 finite square vertices merge");
        assert!(
            d.h0.iter()
                .all(|b| b.birth.is_finite() && b.death.is_finite())
        );
        assert_eq!(
            d.h1.len(),
            1,
            "unit square H1 loop must survive NaN/Inf outliers"
        );
        assert!((d.h1[0].birth - 1.0).abs() < 1e-12);
        assert!((d.h1[0].death - 2.0_f64.sqrt()).abs() < 1e-12);
    }

    #[test]
    fn extreme_finite_scales_avoid_distance_overflow_and_underflow() {
        for scale in [1e200_f64, 1e-200_f64] {
            let square = vec![
                vec![0.0, 0.0],
                vec![scale, 0.0],
                vec![scale, scale],
                vec![0.0, scale],
            ];
            let d = vietoris_rips_persistence(&square);
            assert_eq!(d.h0.len(), 3, "scale={scale:e}: expected 3 H0 bars");
            assert!(
                d.h0.iter()
                    .all(|b| b.death.is_finite() && ((b.death - scale) / scale).abs() < 1e-12),
                "scale={scale:e}: unexpected H0 deaths {:?}",
                d.h0
            );
            assert_eq!(d.h1.len(), 1, "scale={scale:e}: expected 1 H1 bar");
            let expected_death = scale * 2.0_f64.sqrt();
            assert!(
                ((d.h1[0].birth - scale) / scale).abs() < 1e-12,
                "scale={scale:e}: unexpected H1 birth {}",
                d.h1[0].birth
            );
            assert!(
                ((d.h1[0].death - expected_death) / expected_death).abs() < 1e-12,
                "scale={scale:e}: unexpected H1 death {}",
                d.h1[0].death
            );
        }

        // Budgeted summary retains exact scale invariance at extreme magnitudes.
        let unit = vietoris_rips_summary_budgeted(&circle(16, 1.0), 16, 60_000.0);
        for scale in [1e200_f64, 1e-200_f64] {
            let extreme = vietoris_rips_summary_budgeted(&circle(16, scale), 16, 60_000.0);
            assert_eq!(extreme.h1_count, Some(1), "scale={scale:e}");
            assert!(
                (extreme.phi_e.unwrap() - unit.phi_e.unwrap()).abs() < 1e-12,
                "scale={scale:e}: phi_e drifted {} vs {}",
                extreme.phi_e.unwrap(),
                unit.phi_e.unwrap()
            );
        }

        // Persistent entropy stays exact without sum overflow at 1e308 and underflow at 1e-308.
        for scale in [1e308_f64, 1e-308_f64] {
            let (pe, norm) = persistent_entropy(&[scale, scale]);
            assert!(
                (pe - 2.0_f64.ln()).abs() < 1e-12,
                "scale={scale:e}: pe={pe}"
            );
            assert!((norm - 1.0).abs() < 1e-12, "scale={scale:e}: norm={norm}");
        }
    }
}
