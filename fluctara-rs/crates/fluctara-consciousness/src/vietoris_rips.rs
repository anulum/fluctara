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

/// One finite persistence bar: a feature born at `birth` dying at `death`.
#[derive(Debug, Clone, Copy, PartialEq)]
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

/// Finite bars of the Vietoris–Rips filtration in degrees 0 and 1.
///
/// `h0` holds the n−1 component merges (birth 0, death = MST edge weight;
/// the one essential component is not listed). `h1` holds the loops with
/// strictly positive lifetime, unsorted.
#[derive(Debug, Clone, Default)]
pub struct PersistenceDiagram {
    /// Component merges: birth 0, death the merging minimum-spanning-tree edge weight.
    pub h0: Vec<PersistencePair>,
    /// Loops with strictly positive lifetime, in no particular order.
    pub h1: Vec<PersistencePair>,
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

/// Euclidean distance between two points (shorter dimension zero-padded).
fn distance(a: &[f64], b: &[f64]) -> f64 {
    let d = a.len().max(b.len());
    let mut acc = 0.0;
    for k in 0..d {
        let av = a.get(k).copied().unwrap_or(0.0);
        let bv = b.get(k).copied().unwrap_or(0.0);
        acc += (av - bv) * (av - bv);
    }
    acc.sqrt()
}

/// Union-find with path halving; returns the root of `x`.
fn find(parent: &mut [usize], mut x: usize) -> usize {
    while parent[x] != x {
        parent[x] = parent[parent[x]];
        x = parent[x];
    }
    x
}

/// Exact Vietoris–Rips persistence (H0 + H1) of a Euclidean point cloud.
///
/// Fewer than two points yield an empty diagram; two points a single H0 bar;
/// H1 needs at least three. Duplicate points are handled (zero-length bars
/// in H0 are kept — a merge at distance 0 is a real merge; zero-lifetime H1
/// pairs are diagonal points and are dropped).
pub fn vietoris_rips_persistence(cloud: &[Vec<f64>]) -> PersistenceDiagram {
    let n = cloud.len();
    let mut diagram = PersistenceDiagram::default();
    if n < 2 {
        return diagram;
    }

    // Edges sorted by (diameter, i, j): this index order IS the row order of
    // the dimension-2 boundary matrix (facets precede cofaces at equal
    // diameter because edges precede triangles by dimension).
    let mut edges: Vec<(f64, u32, u32)> = Vec::with_capacity(n * (n - 1) / 2);
    for i in 0..n {
        for j in (i + 1)..n {
            edges.push((distance(&cloud[i], &cloud[j]), i as u32, j as u32));
        }
    }
    edges.sort_by(|a, b| a.partial_cmp(b).expect("finite distances"));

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
                death: diam,
            });
        }
    }

    if n < 3 {
        return diagram;
    }

    // Triangles sorted by (diameter, i, j, k); diameter = max of the three
    // edge lengths (clique/flag complex).
    let mut triangles: Vec<(f64, u32, u32, u32)> = Vec::with_capacity(n * (n - 1) * (n - 2) / 6);
    for i in 0..n {
        for j in (i + 1)..n {
            let dij = edges[edge_index[i * n + j] as usize].0;
            for k in (j + 1)..n {
                let dik = edges[edge_index[i * n + k] as usize].0;
                let djk = edges[edge_index[j * n + k] as usize].0;
                triangles.push((dij.max(dik).max(djk), i as u32, j as u32, k as u32));
            }
        }
    }
    triangles.sort_by(|a, b| a.partial_cmp(b).expect("finite diameters"));

    // Standard column reduction of the dimension-2 boundary matrix over Z/2.
    // Columns that reduce to zero are dropped (they are never reducers);
    // non-zero reduced columns are kept keyed by their pivot (largest edge
    // index), so memory stays bounded by the number of pairs, not by C(n,3).
    let mut pivot_of: Vec<i64> = vec![-1; edges.len()]; // edge idx -> stored column
    let mut stored: Vec<Vec<u32>> = Vec::new();
    for &(tri_diam, i, j, k) in &triangles {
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
                        birth,
                        death: tri_diam,
                    });
                }
                pivot_of[pivot as usize] = stored.len() as i64;
                stored.push(column);
                break;
            }
            column = xor_columns(&column, &stored[owner as usize]);
        }
    }

    diagram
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
}
