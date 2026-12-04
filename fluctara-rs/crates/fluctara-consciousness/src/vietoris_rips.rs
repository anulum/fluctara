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
//! younger one, born at 0). H1 comes from persistent cohomology over Z/2
//! reducing the dimension-1 coboundary operator `δ¹` in descending edge order
//! (de Silva, Morozov & Vejdemo-Johansson 2011; Bauer 2021, *Ripser*):
//!
//! - By duality over a field and pairing uniqueness, the `(edge, triangle)`
//!   persistence pairs of `δ¹` are mathematically identical to full-matrix
//!   homology reduction of `∂₂`.
//! - By the clearing lemma, the `n − 1` MST edges from Kruskal are guaranteed
//!   to reduce to zero in `δ¹` and are skipped in O(1).
//! - Triangles are keyed canonically by `(max_edge_idx, opposite_vertex)`
//!   without enumerating or sorting all `C(n, 3)` triangles.
//! - Zero-persistence apparent pairs and unoccupied emergent pairs terminate
//!   in a single linear scan without allocating or sorting coboundaries,
//!   materialising lazily into a flat CSR arena only if a later edge collides
//!   with their pivot.
//! - The enclosing radius `R_enc = min_i max_j d(i, j)` bounds the active
//!   subcomplex because `VR_r` is a contractible cone for every `r >= R_enc`.
//! - Non-trivial Z/2 column reductions use a reusable min-heap scratch buffer
//!   with lazy modulo-2 pivot cancellation so the inner pivot-collision loop
//!   performs zero O(|col|) linear merges and zero per-step heap allocations.
//!
//! All triangles up to the full enclosing scale participate implicitly, so no
//! H1 class is essential (the terminal complex is a cone) and every positive
//! edge is paired. Callers should still bound live clouds via `subsample_max`
//! (e.g. `DEFAULT_LIVE_SUBSAMPLE_MAX` or `TCBOConfig::subsample_max`).

use std::cmp::Reverse;
use std::collections::BinaryHeap;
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

/// Open-addressed power-of-two map from packed triangle key `((max_e << 32) | opp)`
/// to either a materialised CSR column id (`>= 0`) or a lazily materialised positive
/// edge index encoded as `-(edge_idx as i64) - 1` (`< 0`).
///
/// Empty slots hold `u64::MAX`, which cannot collide with any valid triangle key
/// because `max_e < edges.len() < u32::MAX`.
struct PivotTable {
    entries: Vec<(u64, i64)>,
    mask: usize,
    shift: u32,
    len: usize,
}

impl PivotTable {
    const EMPTY: u64 = u64::MAX;

    fn with_capacity(min_entries: usize) -> Self {
        let cap = min_entries.saturating_mul(2).next_power_of_two().max(64);
        Self {
            entries: vec![(Self::EMPTY, 0); cap],
            mask: cap - 1,
            shift: 64 - cap.trailing_zeros(),
            len: 0,
        }
    }

    #[inline]
    fn slot(&self, key: u64) -> usize {
        let mixed = key ^ (key >> 32);
        (mixed.wrapping_mul(0x9E37_79B9_7F4A_7C15) >> self.shift) as usize
    }

    #[inline]
    fn get(&self, key: u64) -> Option<i64> {
        let mut idx = self.slot(key);
        loop {
            let (k, v) = self.entries[idx];
            if k == key {
                return Some(v);
            }
            if k == Self::EMPTY {
                return None;
            }
            idx = (idx + 1) & self.mask;
        }
    }

    fn grow(&mut self) {
        let new_cap = self.entries.len() * 2;
        let new_mask = new_cap - 1;
        let new_shift = 64 - new_cap.trailing_zeros();
        let mut next = vec![(Self::EMPTY, 0); new_cap];
        for &(k, v) in &self.entries {
            if k != Self::EMPTY {
                let mixed = k ^ (k >> 32);
                let mut idx = (mixed.wrapping_mul(0x9E37_79B9_7F4A_7C15) >> new_shift) as usize;
                while next[idx].0 != Self::EMPTY {
                    idx = (idx + 1) & new_mask;
                }
                next[idx] = (k, v);
            }
        }
        self.entries = next;
        self.mask = new_mask;
        self.shift = new_shift;
    }

    fn insert(&mut self, key: u64, value: i64) {
        if (self.len + 1) * 10 >= self.entries.len() * 7 {
            self.grow();
        }
        let mut idx = self.slot(key);
        loop {
            let (k, _) = self.entries[idx];
            if k == Self::EMPTY {
                self.entries[idx] = (key, value);
                self.len += 1;
                return;
            }
            if k == key {
                self.entries[idx].1 = value;
                return;
            }
            idx = (idx + 1) & self.mask;
        }
    }
}

/// Canonical filtration key `((max_edge_idx << 32) | opposite_vertex)` for triangle `{u, v, w}`.
///
/// The key is a bijection on triangles, identical regardless of which of its three edges
/// `{u, v}`, `{u, w}`, `{v, w}` reaches it, and strictly monotone in triangle diameter
/// because `edges` is sorted non-decreasingly by length.
#[inline]
fn triangle_key(e_uv: u32, u: u32, v: u32, w: u32, e_uw: u32, e_vw: u32) -> u64 {
    let (max_e, opp) = if e_uv > e_uw && e_uv > e_vw {
        (e_uv, w)
    } else if e_uw > e_vw {
        (e_uw, v)
    } else {
        (e_vw, u)
    };
    ((max_e as u64) << 32) | (opp as u64)
}

/// Assemble all cofaces of `e_idx` with `max_e < active_edges` except `skip_pivot`
/// into a reusable scratch buffer (no sorting required for min-heap reduction).
fn collect_coboundary_without_pivot(
    e_idx: u32,
    skip_pivot: u64,
    active_edges: u32,
    edges: &[(f64, u32, u32)],
    edge_index: &[u32],
    n: usize,
    out: &mut Vec<u64>,
) {
    out.clear();
    let (_, u, v) = edges[e_idx as usize];
    let row_u = &edge_index[u as usize * n..(u as usize + 1) * n];
    let row_v = &edge_index[v as usize * n..(v as usize + 1) * n];
    for w in 0..n {
        let w_u32 = w as u32;
        if w_u32 == u || w_u32 == v {
            continue;
        }
        let key = triangle_key(e_idx, u, v, w_u32, row_u[w], row_v[w]);
        if (key >> 32) < u64::from(active_edges) && key != skip_pivot {
            out.push(key);
        }
    }
}

/// Pop the smallest surviving entry modulo 2 from a min-heap (equal keys cancel in pairs).
#[inline]
fn pop_pivot(heap: &mut BinaryHeap<Reverse<u64>>) -> Option<u64> {
    while let Some(Reverse(top)) = heap.pop() {
        if heap.peek() == Some(&Reverse(top)) {
            heap.pop();
        } else {
            return Some(top);
        }
    }
    None
}

/// Shared Vietoris–Rips H0 (Kruskal) + H1 (Ripser persistent cohomology `δ¹`) core.
///
/// When `budget` is `Some((start, limit_ms))`, wall-clock time is checked periodically
/// before and during coboundary reduction; exceeding the budget stops H1 computation
/// cleanly and returns `(diagram, true)` with exact H0 bars.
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

    // Edges sorted by (diameter, i, j): every pair `(i, j)` with `i < j` is unique,
    // so unstable sort yields the exact canonical filtration order without extra memory.
    // Track per-vertex eccentricity simultaneously to obtain the exact enclosing radius
    // `R_enc = min_i max_j d(i, j)` (Bauer 2021): for all `r >= R_enc` the complex is
    // a cone (`H_1 = 0`), so no H1 bar can be born or die strictly above `R_enc`.
    let mut edges: Vec<(f64, u32, u32)> = Vec::with_capacity(n * (n - 1) / 2);
    let mut max_dist = vec![0.0_f64; n];
    for i in 0..n {
        for j in (i + 1)..n {
            let d = distance(finite_points[i], finite_points[j]);
            if d > max_dist[i] {
                max_dist[i] = d;
            }
            if d > max_dist[j] {
                max_dist[j] = d;
            }
            edges.push((d, i as u32, j as u32));
        }
    }
    let enclosing_radius = max_dist.iter().copied().fold(f64::INFINITY, f64::min);
    edges.sort_unstable_by(|a, b| a.0.total_cmp(&b.0).then(a.1.cmp(&b.1)).then(a.2.cmp(&b.2)));

    // Symmetric lookup `(u, v) -> sorted-edge index` with `u32::MAX` on the diagonal
    // so coboundary scans stream sequentially along contiguous rows `row_u` and `row_v`.
    let mut edge_index = vec![u32::MAX; n * n];
    for (idx, &(_, i, j)) in edges.iter().enumerate() {
        let u = i as usize;
        let v = j as usize;
        edge_index[u * n + v] = idx as u32;
        edge_index[v * n + u] = idx as u32;
    }

    // H0: Kruskal — each merging edge is a finite bar [0, diam) and a negative edge
    // in dimension 0, so by the clearing lemma its `δ¹` column reduces to zero.
    let mut is_mst_edge = vec![false; edges.len()];
    let mut parent: Vec<usize> = (0..n).collect();
    for (idx, &(diam, i, j)) in edges.iter().enumerate() {
        let (ri, rj) = (find(&mut parent, i as usize), find(&mut parent, j as usize));
        if ri != rj {
            parent[ri] = rj;
            is_mst_edge[idx] = true;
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

    // Subcomplex up to the enclosing radius is contractible (a cone) at `R_enc`, so
    // every H1 pair lies strictly inside `edges[..active_edges]`.
    let active_edges = if enclosing_radius.is_finite() {
        edges.partition_point(|&(d, _, _)| d <= enclosing_radius)
    } else {
        edges.len()
    };
    let active_edges_u32 = active_edges as u32;

    // H1: Persistent cohomology (`δ¹`) over Z/2 in descending edge order.
    // - `apparent_opp[e]` records the opposite vertex `w` of a zero-persistence apparent
    //   pair `(e, (e, w))` without allocating, sorting, or hashing.
    // - `pivot_table` maps non-apparent pivots (and lazily materialised apparent pivots)
    //   to CSR column indices (`>= 0`) or lazy emergent edge indices (`-(e as i64) - 1`).
    // - A reusable min-heap performs lazy modulo-2 pivot cancellation without O(|col|)
    //   linear merges or per-collision heap allocations.
    let mut apparent_opp: Vec<u32> = vec![u32::MAX; active_edges];
    let mut pivot_table = PivotTable::with_capacity(n.saturating_mul(4).max(32));
    let mut stored_data: Vec<u64> = Vec::new();
    let mut stored_ranges: Vec<(usize, usize)> = Vec::new();
    let mut work_heap: BinaryHeap<Reverse<u64>> = BinaryHeap::with_capacity(n * 4);
    let mut lazy_buf: Vec<u64> = Vec::with_capacity(n);

    for (edge_step, e_idx_usize) in (0..active_edges).rev().enumerate() {
        if edge_step & 63 == 0 && budget_exceeded(budget) {
            return (diagram, true);
        }
        if is_mst_edge[e_idx_usize] {
            continue;
        }

        let e_idx = e_idx_usize as u32;
        let (birth, u, v) = edges[e_idx_usize];
        let row_u = &edge_index[u as usize * n..(u as usize + 1) * n];
        let row_v = &edge_index[v as usize * n..(v as usize + 1) * n];

        // Single-pass apparent-pair & minimum-coface discovery within `active_edges`.
        let mut min_key = u64::MAX;
        let mut apparent_w = u32::MAX;
        for w in 0..n {
            let w_u32 = w as u32;
            if w_u32 == u || w_u32 == v {
                continue;
            }
            let e_uw = row_u[w];
            let e_vw = row_v[w];
            if e_uw < e_idx && e_vw < e_idx {
                // First `w` in ascending order with `max_e == e_idx` is guaranteed to be
                // the unique minimum-key coface of `e_idx` and an unoccupied apparent pair.
                apparent_w = w_u32;
                break;
            }
            let key = triangle_key(e_idx, u, v, w_u32, e_uw, e_vw);
            if (key >> 32) < u64::from(active_edges_u32) && key < min_key {
                min_key = key;
            }
        }

        if apparent_w != u32::MAX {
            apparent_opp[e_idx_usize] = apparent_w;
            continue;
        }
        if min_key == u64::MAX {
            continue;
        }

        // Emergent-pair fast path: if `min_key` is unoccupied, pair immediately with zero
        // coboundary sorting or CSR storage; materialise lazily only on a later collision.
        let min_max_e = (min_key >> 32) as usize;
        let min_opp = min_key as u32;
        if apparent_opp[min_max_e] != min_opp && pivot_table.get(min_key).is_none() {
            let death = edges[min_max_e].0;
            if death > birth {
                diagram.h1.push(PersistencePair {
                    birth: normalise_zero(birth),
                    death: normalise_zero(death),
                });
            }
            pivot_table.insert(min_key, -(e_idx as i64) - 1);
            continue;
        }

        // Full Z/2 coboundary reduction using the reusable min-heap scratch buffer.
        work_heap.clear();
        for w in 0..n {
            let w_u32 = w as u32;
            if w_u32 == u || w_u32 == v {
                continue;
            }
            let key = triangle_key(e_idx, u, v, w_u32, row_u[w], row_v[w]);
            if (key >> 32) < u64::from(active_edges_u32) {
                work_heap.push(Reverse(key));
            }
        }

        let mut reduction_steps: usize = 0;
        while let Some(pivot) = pop_pivot(&mut work_heap) {
            if reduction_steps & 63 == 0 && budget_exceeded(budget) {
                return (diagram, true);
            }
            reduction_steps += 1;

            let p_max_e = (pivot >> 32) as usize;
            let p_opp = pivot as u32;

            let owner_id: Option<usize> = if let Some(raw_owner) = pivot_table.get(pivot) {
                if raw_owner >= 0 {
                    Some(raw_owner as usize)
                } else {
                    let lazy_edge = (-raw_owner - 1) as u32;
                    collect_coboundary_without_pivot(
                        lazy_edge,
                        pivot,
                        active_edges_u32,
                        &edges,
                        &edge_index,
                        n,
                        &mut lazy_buf,
                    );
                    let start = stored_data.len();
                    stored_data.extend_from_slice(&lazy_buf);
                    let id = stored_ranges.len();
                    stored_ranges.push((start, stored_data.len()));
                    pivot_table.insert(pivot, id as i64);
                    Some(id)
                }
            } else if apparent_opp[p_max_e] == p_opp {
                collect_coboundary_without_pivot(
                    p_max_e as u32,
                    pivot,
                    active_edges_u32,
                    &edges,
                    &edge_index,
                    n,
                    &mut lazy_buf,
                );
                let start = stored_data.len();
                stored_data.extend_from_slice(&lazy_buf);
                let id = stored_ranges.len();
                stored_ranges.push((start, stored_data.len()));
                pivot_table.insert(pivot, id as i64);
                Some(id)
            } else {
                None
            };

            match owner_id {
                None => {
                    let death = edges[p_max_e].0;
                    if death > birth {
                        diagram.h1.push(PersistencePair {
                            birth: normalise_zero(birth),
                            death: normalise_zero(death),
                        });
                    }
                    let start = stored_data.len();
                    while let Some(entry) = pop_pivot(&mut work_heap) {
                        stored_data.push(entry);
                    }
                    let id = stored_ranges.len();
                    stored_ranges.push((start, stored_data.len()));
                    pivot_table.insert(pivot, id as i64);
                    break;
                }
                Some(id) => {
                    let (start, end) = stored_ranges[id];
                    for &entry in &stored_data[start..end] {
                        work_heap.push(Reverse(entry));
                    }
                }
            }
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

    type BitPairList = Vec<(u64, u64)>;

    /// Standalone `∂₂` homology reference oracle (original triangle-column reduction)
    /// used to verify bit-exact H0/H1 persistence equivalence across large clouds.
    fn homology_d2_reference(cloud: &[Vec<f64>]) -> (BitPairList, BitPairList) {
        let finite: Vec<&[f64]> = cloud
            .iter()
            .filter(|pt| pt.iter().all(|v| v.is_finite()))
            .map(Vec::as_slice)
            .collect();
        let n = finite.len();
        if n < 2 {
            return (Vec::new(), Vec::new());
        }
        let mut edges: Vec<(f64, u32, u32)> = Vec::with_capacity(n * (n - 1) / 2);
        for i in 0..n {
            for j in (i + 1)..n {
                edges.push((distance(finite[i], finite[j]), i as u32, j as u32));
            }
        }
        edges.sort_by(|a, b| a.0.total_cmp(&b.0).then(a.1.cmp(&b.1)).then(a.2.cmp(&b.2)));
        let mut edge_index = vec![0u32; n * n];
        for (idx, &(_, i, j)) in edges.iter().enumerate() {
            edge_index[i as usize * n + j as usize] = idx as u32;
        }
        let mut parent: Vec<usize> = (0..n).collect();
        let mut h0 = Vec::new();
        for &(diam, i, j) in &edges {
            let (ri, rj) = (find(&mut parent, i as usize), find(&mut parent, j as usize));
            if ri != rj {
                parent[ri] = rj;
                h0.push((0.0_f64.to_bits(), normalise_zero(diam).to_bits()));
            }
        }
        if n < 3 {
            return (h0, Vec::new());
        }
        let mut triangles: Vec<(f64, u32, u32, u32)> =
            Vec::with_capacity(n * (n - 1) * (n - 2) / 6);
        for i in 0..n {
            for j in (i + 1)..n {
                let dij = edges[edge_index[i * n + j] as usize].0;
                for k in (j + 1)..n {
                    let dik = edges[edge_index[i * n + k] as usize].0;
                    let djk = edges[edge_index[j * n + k] as usize].0;
                    let d = dij.max(dik).max(djk);
                    triangles.push((d, i as u32, j as u32, k as u32));
                }
            }
        }
        triangles.sort_by(|a, b| {
            a.0.total_cmp(&b.0)
                .then(a.1.cmp(&b.1))
                .then(a.2.cmp(&b.2))
                .then(a.3.cmp(&b.3))
        });
        let mut pivot_of: Vec<i64> = vec![-1; edges.len()];
        let mut stored: Vec<Vec<u32>> = Vec::new();
        let mut h1 = Vec::new();
        for &(tri_diam, i, j, k) in &triangles {
            let mut col = vec![
                edge_index[i as usize * n + j as usize],
                edge_index[i as usize * n + k as usize],
                edge_index[j as usize * n + k as usize],
            ];
            col.sort_unstable();
            while let Some(&pivot) = col.last() {
                let owner = pivot_of[pivot as usize];
                if owner < 0 {
                    let birth = edges[pivot as usize].0;
                    if tri_diam > birth {
                        h1.push((
                            normalise_zero(birth).to_bits(),
                            normalise_zero(tri_diam).to_bits(),
                        ));
                    }
                    pivot_of[pivot as usize] = stored.len() as i64;
                    stored.push(col);
                    break;
                }
                let a = &col;
                let b = &stored[owner as usize];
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
                col = out;
            }
        }
        h0.sort_unstable();
        h1.sort_unstable();
        (h0, h1)
    }

    #[test]
    fn cohomology_matches_homology_reference_bit_for_bit_across_topologies() {
        let noisy_circle = |points: usize| -> Vec<Vec<f64>> {
            (0..points)
                .map(|i| {
                    let t = i as f64 / points as f64 * std::f64::consts::TAU;
                    let wobble = 1.0 + 0.05 * (7.0 * t).sin();
                    vec![wobble * t.cos(), wobble * t.sin()]
                })
                .collect()
        };

        // 2D lattice with heavy edge/triangle distance ties.
        let mut grid_4x4 = Vec::new();
        for r in 0..4 {
            for c in 0..4 {
                grid_4x4.push(vec![r as f64, c as f64]);
            }
        }

        // Figure-8 with two simultaneous H1 loops and a shared centre.
        let mut figure_eight = Vec::new();
        for i in 0..14 {
            let t = i as f64 / 14.0 * std::f64::consts::TAU;
            figure_eight.push(vec![t.cos() - 1.0, t.sin()]);
        }
        for i in 1..14 {
            let t = i as f64 / 14.0 * std::f64::consts::TAU;
            figure_eight.push(vec![1.0 - t.cos(), t.sin()]);
        }

        // Flat torus S^1 x S^1 in R^4 (two prominent H1 loops).
        let mut torus = Vec::new();
        for a in 0..5 {
            let ta = a as f64 / 5.0 * std::f64::consts::TAU;
            for b in 0..5 {
                let tb = b as f64 / 5.0 * std::f64::consts::TAU;
                torus.push(vec![ta.cos(), ta.sin(), tb.cos(), tb.sin()]);
            }
        }

        let mut cases: Vec<(&str, Vec<Vec<f64>>)> = vec![
            ("circle_12", circle(12, 1.0)),
            ("circle_24", circle(24, 1.0)),
            ("noisy_circle_16", noisy_circle(16)),
            ("noisy_circle_24", noisy_circle(24)),
            ("noisy_circle_32", noisy_circle(32)),
            ("grid_4x4_tied", grid_4x4),
            ("figure_eight", figure_eight),
            ("torus_s1xs1", torus),
        ];

        // Deterministic 3D pseudo-random clouds exercising deep reduction chains.
        let mut seed: u64 = 0xCAFE_BABE_1234_5678;
        let mut next = || {
            seed = seed
                .wrapping_mul(6364136223846793005)
                .wrapping_add(1442695040888963407);
            ((seed >> 33) as f64) / (u32::MAX as f64)
        };
        for idx in 0..8 {
            let n = 10 + idx * 3;
            let cloud = (0..n)
                .map(|_| vec![next() * 5.0, next() * 5.0, next() * 5.0])
                .collect();
            cases.push((
                match idx {
                    0 => "rand3d_10",
                    1 => "rand3d_13",
                    2 => "rand3d_16",
                    3 => "rand3d_19",
                    4 => "rand3d_22",
                    5 => "rand3d_25",
                    6 => "rand3d_28",
                    _ => "rand3d_31",
                },
                cloud,
            ));
        }

        for (label, cloud) in &cases {
            let diag = vietoris_rips_persistence(cloud);
            let mut got_h0: Vec<(u64, u64)> = diag
                .h0
                .iter()
                .map(|p| (p.birth.to_bits(), p.death.to_bits()))
                .collect();
            let mut got_h1: Vec<(u64, u64)> = diag
                .h1
                .iter()
                .map(|p| (p.birth.to_bits(), p.death.to_bits()))
                .collect();
            got_h0.sort_unstable();
            got_h1.sort_unstable();

            let (ref_h0, ref_h1) = homology_d2_reference(cloud);
            assert_eq!(got_h0, ref_h0, "H0 mismatch on {label}");
            assert_eq!(got_h1, ref_h1, "H1 mismatch on {label}");
        }
    }

    #[test]
    fn triangle_key_is_invariant_across_all_three_edge_orientations() {
        // Test all 6 relative orderings of (e_ab, e_ac, e_bc) for vertices (2, 7, 13).
        let perms = [
            (10u32, 20u32, 30u32),
            (10, 30, 20),
            (20, 10, 30),
            (20, 30, 10),
            (30, 10, 20),
            (30, 20, 10),
        ];
        for (e_ab, e_ac, e_bc) in perms {
            let from_ab = triangle_key(e_ab, 2, 7, 13, e_ac, e_bc);
            let from_ac = triangle_key(e_ac, 2, 13, 7, e_ab, e_bc);
            let from_bc = triangle_key(e_bc, 7, 13, 2, e_ab, e_ac);
            assert_eq!(from_ab, from_ac);
            assert_eq!(from_ab, from_bc);
        }
    }

    #[test]
    fn pivot_table_preserves_entries_across_growth_and_overwrite() {
        let mut table = PivotTable::with_capacity(4);
        for i in 0..256u64 {
            let key = (i << 32) | (i & 0xFF);
            table.insert(key, -(i as i64) - 1);
        }
        for i in 0..256u64 {
            let key = (i << 32) | (i & 0xFF);
            assert_eq!(table.get(key), Some(-(i as i64) - 1));
            table.insert(key, i as i64);
        }
        for i in 0..256u64 {
            let key = (i << 32) | (i & 0xFF);
            assert_eq!(table.get(key), Some(i as i64));
        }
        assert_eq!(table.get((999u64 << 32) | 1), None);
    }
}
