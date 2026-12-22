-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Commercial license available
-- © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
-- © Code 2020–2026 Miroslav Šotek. All rights reserved.
-- ORCID: 0009-0009-3560-0851
-- Contact: www.anulum.li | protoscience@anulum.li
-- Fluctara — Machine-checked bound on the sample peak of a mix
import CouplingPotential
/-!
# Sample peak of a carrier and a bed

The web player admits a bed under a carrier by a bound on the summed sample peak
(`src/lib/ambient/headroom.ts` of the web application). The bound rests on three statements:

* `mix_peak`: the peak of a mix is at most the sum of gain times peak over its scenes;
* `peak_between_knots`: where each gain lies on or below the line between two knots, that sum is
  never above the larger of its values at the two knots, so it is enough to evaluate the knots;
* `bed_fits`: a bed whose gain is at most the ceiling minus the carrier's bound keeps the mix
  within the ceiling.

`scenes` counts the scheduled scenes, `g` is a gain, `p` a peak and `x` a sample. The proofs hold
in every ordered commutative ring, so also for the real numbers. They speak about samples. The peak
between two samples and the rounding of floating-point numbers are outside the model.
-/

namespace Fluctara

open Lean.Grind Std

variable {R : Type} [CommRing R] [LE R] [LT R] [LawfulOrderLT R] [IsLinearOrder R] [OrderedRing R]

/-- The largest value `Σᵢ g i * p i` that scenes with peaks `p` can reach at the gains `g`. -/
def peakBound (g p : Nat → R) (scenes : Nat) : R :=
  sum (fun i => g i * p i) scenes

/-- The peak of a mix is at most the sum of gain times peak. -/
theorem mix_peak {g p x : Nat → R} (hg : ∀ i, 0 ≤ g i) (hx : ∀ i, -p i ≤ x i ∧ x i ≤ p i)
    (scenes : Nat) :
    -peakBound g p scenes ≤ sum (fun i => g i * x i) scenes ∧
      sum (fun i => g i * x i) scenes ≤ peakBound g p scenes := by
  have upper : sum (fun i => g i * x i) scenes ≤ peakBound g p scenes := by
    refine sum_le fun i => ?_
    have := mul_nonneg' (hg i) (show 0 ≤ p i - x i by have := (hx i).2; grind)
    grind
  have lower : sum (fun i => (-1) * (g i * p i)) scenes ≤ sum (fun i => g i * x i) scenes := by
    refine sum_le fun i => ?_
    have := mul_nonneg' (hg i) (show 0 ≤ x i + p i by have := (hx i).1; grind)
    grind
  rw [sum_mul] at lower
  unfold peakBound at upper ⊢
  constructor <;> grind

/-- Between two knots the bound stays below any value that both knots stay below. `u` and `v` are
the weights of the knots, and `a i`, `b i` the gains there. -/
theorem peak_between_knots {g a b p : Nat → R} {u v m : R} (hu : 0 ≤ u) (hv : 0 ≤ v)
    (one : u + v = 1) (hp : ∀ i, 0 ≤ p i) (hg : ∀ i, g i ≤ u * a i + v * b i) {scenes : Nat}
    (left : peakBound a p scenes ≤ m) (right : peakBound b p scenes ≤ m) :
    peakBound g p scenes ≤ m := by
  have line : peakBound g p scenes ≤ u * peakBound a p scenes + v * peakBound b p scenes := by
    unfold peakBound
    rw [← sum_mul, ← sum_mul, ← sum_add]
    refine sum_le fun i => ?_
    have := mul_nonneg' (hp i) (show 0 ≤ u * a i + v * b i - g i by have := hg i; grind)
    grind
  have l := mul_nonneg' hu (show 0 ≤ m - peakBound a p scenes by grind)
  have r := mul_nonneg' hv (show 0 ≤ m - peakBound b p scenes by grind)
  have total : u * m + v * m = m := by
    have : (u + v) * m = 1 * m := by rw [one]
    grind
  grind

/-- A bed sample `y` within full scale, at a gain `h` that the carrier's bound leaves free, keeps
the whole mix within the ceiling. -/
theorem bed_fits {g p x : Nat → R} {h y ceiling : R} (hg : ∀ i, 0 ≤ g i)
    (hx : ∀ i, -p i ≤ x i ∧ x i ≤ p i) (hy : -1 ≤ y ∧ y ≤ 1) (hh : 0 ≤ h) {scenes : Nat}
    (room : h ≤ ceiling - peakBound g p scenes) :
    -ceiling ≤ sum (fun i => g i * x i) scenes + h * y ∧
      sum (fun i => g i * x i) scenes + h * y ≤ ceiling := by
  have carrier := mix_peak hg hx scenes
  have above := mul_nonneg' hh (show 0 ≤ 1 - y by have := hy.2; grind)
  have below := mul_nonneg' hh (show 0 ≤ 1 + y by have := hy.1; grind)
  constructor <;> grind

/-- info: 'Fluctara.mix_peak' depends on axioms: [propext, Classical.choice, Quot.sound] -/
#guard_msgs in #print axioms mix_peak

/-- info: 'Fluctara.peak_between_knots' depends on axioms: [propext, Classical.choice, Quot.sound] -/
#guard_msgs in #print axioms peak_between_knots

/-- info: 'Fluctara.bed_fits' depends on axioms: [propext, Classical.choice, Quot.sound] -/
#guard_msgs in #print axioms bed_fits

end Fluctara
