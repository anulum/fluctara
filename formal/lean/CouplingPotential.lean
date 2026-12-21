-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Commercial license available
-- © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
-- © Code 2020–2026 Miroslav Šotek. All rights reserved.
-- ORCID: 0009-0009-3560-0851
-- Contact: www.anulum.li | protoscience@anulum.li
-- Fluctara — Machine-checked properties of the coupling potential
/-!
# Coupling potential of the phase model

`coupling_potential` in `fluctara-rs/crates/fluctara-physics/src/sec_functional.rs` evaluates
`Σᵢ Σⱼ K i j * (1 - cos (θᵢ - θⱼ))`. These theorems state what holds for that term, and for that
term only: its factored form, its bounds, and when it cannot increase.

The proofs hold in every ordered commutative ring, so also for the real numbers. A phase is given
by its cosine `c` and sine `s` with `c * c + s * s = 1`. The addition theorems for sine and cosine
and the chain rule enter through the definitions of `potential`, `drift` and `rate`. Rounding of
floating-point numbers, noise and the size of a time step are outside the model.
-/

namespace Fluctara

open Lean.Grind Std

variable {R : Type} [CommRing R]

/-- The sum of `f 0`, …, `f (n - 1)`. -/
def sum (f : Nat → R) : Nat → R
  | 0 => 0
  | n + 1 => sum f n + f n

theorem sum_congr {f g : Nat → R} (h : ∀ i, f i = g i) (n : Nat) : sum f n = sum g n := by
  have : f = g := funext h
  rw [this]

theorem sum_add (f g : Nat → R) (n : Nat) : sum (fun i => f i + g i) n = sum f n + sum g n := by
  induction n with
  | zero => simp only [sum]; grind
  | succ n ih => simp only [sum, ih]; grind

theorem sum_mul (a : R) (f : Nat → R) (n : Nat) : sum (fun i => a * f i) n = a * sum f n := by
  induction n with
  | zero => simp only [sum]; grind
  | succ n ih => simp only [sum, ih]; grind

theorem sum_zero (n : Nat) : sum (fun _ => (0 : R)) n = 0 := by
  induction n with
  | zero => rfl
  | succ n ih => simp only [sum, ih]; grind

theorem sum_comm (f : Nat → Nat → R) (n m : Nat) :
    sum (fun i => sum (f i) m) n = sum (fun j => sum (fun i => f i j) n) m := by
  induction n with
  | zero => simp only [sum]; exact (sum_zero m).symm
  | succ n ih => simp only [sum, ih, sum_add]

/-- `V = Σᵢ Σⱼ K i j * (1 - cos (θᵢ - θⱼ))`, with the cosine expanded by the addition theorem. -/
def potential (K : Nat → Nat → R) (c s : Nat → R) (n : Nat) : R :=
  sum (fun i => sum (fun j => K i j * (1 - (c i * c j + s i * s j))) n) n

/-- The total coupling. -/
def total (K : Nat → Nat → R) (n : Nat) : R :=
  sum (fun i => sum (K i) n) n

/-- The factored form that `coupling_potential` evaluates. -/
theorem potential_factored (K : Nat → Nat → R) (c s : Nat → R) (n : Nat) :
    potential K c s n =
      total K n - (sum (fun i => c i * sum (fun j => K i j * c j) n) n
        + sum (fun i => s i * sum (fun j => K i j * s j) n) n) := by
  have row (i : Nat) : sum (fun j => K i j * (1 - (c i * c j + s i * s j))) n
      = sum (K i) n + (-1) * (c i * sum (fun j => K i j * c j) n + s i * sum (fun j => K i j * s j) n) := by
    rw [← sum_mul, ← sum_mul, ← sum_add, ← sum_mul, ← sum_add]
    exact sum_congr (fun j => by grind) n
  unfold potential total
  rw [sum_congr row, sum_add, sum_mul, sum_add]
  grind

section Order

variable [LE R] [LT R] [LawfulOrderLT R] [IsLinearOrder R] [OrderedRing R]

theorem sum_nonneg {f : Nat → R} {n : Nat} (h : ∀ i, 0 ≤ f i) : 0 ≤ sum f n := by
  induction n with
  | zero => simp only [sum]; grind
  | succ n ih => simp only [sum]; have := h n; grind

theorem square_nonneg (a : R) : 0 ≤ a * a := by
  have := OrderedRing.sq_nonneg (a := a)
  grind

theorem mul_nonneg' {a b : R} (ha : 0 ≤ a) (hb : 0 ≤ b) : 0 ≤ a * b :=
  OrderedRing.mul_nonneg ha hb

/-- `cos (θᵢ - θⱼ)` lies between `-1` and `1`. -/
theorem cos_diff_bounds {c s d t : R} (h : c * c + s * s = 1) (k : d * d + t * t = 1) :
    0 ≤ (1 - (c * d + s * t)) + (1 - (c * d + s * t)) ∧
    0 ≤ (1 + (c * d + s * t)) + (1 + (c * d + s * t)) := by
  have a := square_nonneg (c - d)
  have b := square_nonneg (s - t)
  have e := square_nonneg (c + d)
  have f := square_nonneg (s + t)
  constructor <;> grind

theorem sum_le {f g : Nat → R} {n : Nat} (h : ∀ i, f i ≤ g i) : sum f n ≤ sum g n := by
  induction n with
  | zero => simp only [sum]; grind
  | succ n ih => simp only [sum]; have := h n; grind

/-- With couplings that are not negative, the potential is not negative. -/
theorem potential_nonneg {K : Nat → Nat → R} {c s : Nat → R} (hK : ∀ i j, 0 ≤ K i j)
    (unit : ∀ i, c i * c i + s i * s i = 1) (n : Nat) : 0 ≤ potential K c s n := by
  refine sum_nonneg fun i => sum_nonneg fun j => mul_nonneg' (hK i j) ?_
  have := (cos_diff_bounds (unit i) (unit j)).1
  grind

/-- The potential is at most twice the total coupling, the value `v_max` normalises by. -/
theorem potential_le {K : Nat → Nat → R} {c s : Nat → R} (hK : ∀ i j, 0 ≤ K i j)
    (unit : ∀ i, c i * c i + s i * s i = 1) (n : Nat) : potential K c s n ≤ 2 * total K n := by
  unfold potential total
  rw [← sum_mul]
  refine sum_le fun i => ?_
  rw [← sum_mul]
  refine sum_le fun j => ?_
  have h := (cos_diff_bounds (unit i) (unit j)).2
  have := mul_nonneg' (hK i j) (show 0 ≤ 1 + (c i * c j + s i * s j) by grind)
  grind

end Order

/-- Equal phases have no coupling potential. -/
theorem potential_aligned (K : Nat → Nat → R) (c s : R) (unit : c * c + s * s = 1) (n : Nat) :
    potential K (fun _ => c) (fun _ => s) n = 0 := by
  have row (i : Nat) : sum (fun j => K i j * (1 - (c * c + s * s))) n = 0 := by
    rw [unit, sum_congr (g := fun _ => 0) (fun j => by grind), sum_zero]
  unfold potential
  rw [sum_congr row, sum_zero]

/-- The coupling part of the phase velocity: `Σⱼ K i j * sin (θⱼ - θᵢ)`. -/
def drift (K : Nat → Nat → R) (c s : Nat → R) (n i : Nat) : R :=
  sum (fun j => K i j * (s j * c i - c j * s i)) n

/-- The time derivative of the potential when phase `i` moves with velocity `v i`. The chain
rule gives `K i j * sin (θᵢ - θⱼ) * (v i - v j)` for each pair. -/
def rate (K : Nat → Nat → R) (c s v : Nat → R) (n : Nat) : R :=
  sum (fun i => sum (fun j => K i j * (s i * c j - c i * s j) * (v i - v j)) n) n

/-- For symmetric couplings the rate depends on the velocities only through the drift. -/
theorem rate_eq {K : Nat → Nat → R} (sym : ∀ i j, K i j = K j i) (c s v : Nat → R) (n : Nat) :
    rate K c s v n = (-2) * sum (fun i => v i * drift K c s n i) n := by
  have split (i : Nat) : sum (fun j => K i j * (s i * c j - c i * s j) * (v i - v j)) n
      = (-1) * (v i * drift K c s n i)
        + (-1) * sum (fun j => v j * (K j i * (s i * c j - c i * s j))) n := by
    unfold drift
    rw [← sum_mul, ← sum_mul, ← sum_mul, ← sum_add]
    exact sum_congr (fun j => by rw [sym j i]; grind) n
  have swap : sum (fun i => sum (fun j => v j * (K j i * (s i * c j - c i * s j))) n) n
      = sum (fun i => v i * drift K c s n i) n := by
    rw [sum_comm]
    refine sum_congr (fun i => ?_) n
    unfold drift
    rw [sum_mul]
  unfold rate
  rw [sum_congr split, sum_add, sum_mul, sum_mul, swap]
  grind

/-- With equal natural rates `w`, the potential never increases along the model's flow. -/
theorem rate_nonpos [LE R] [LT R] [LawfulOrderLT R] [IsLinearOrder R] [OrderedRing R]
    {K : Nat → Nat → R} (sym : ∀ i j, K i j = K j i) (c s : Nat → R) (w : R) (n : Nat) :
    rate K c s (fun i => w + drift K c s n i) n ≤ 0 := by
  have shift : rate K c s (fun i => w + drift K c s n i) n = rate K c s (drift K c s n) n := by
    unfold rate
    exact sum_congr (fun i => sum_congr (fun j => by grind) n) n
  have squares : 0 ≤ sum (fun i => drift K c s n i * drift K c s n i) n :=
    sum_nonneg fun i => square_nonneg _
  rw [shift, rate_eq sym]
  grind

/-- With different natural rates the potential can increase: two oscillators a quarter turn
apart, unit coupling, rates `3` and `0`. So no stability claim covers the catalogue's rates. -/
theorem rate_can_increase :
    let K : Nat → Nat → Int := fun i j => if i = j then 0 else 1
    let c : Nat → Int := fun i => if i = 0 then 0 else 1
    let s : Nat → Int := fun i => if i = 0 then 1 else 0
    let w : Nat → Int := fun i => if i = 0 then 3 else 0
    0 < rate K c s (fun i => w i + drift K c s 2 i) 2 := by
  decide

end Fluctara

/-! The build fails when a proof starts to rely on another axiom, `sorry` included. -/

/-- info: 'Fluctara.potential_factored' depends on axioms: [propext, Classical.choice, Quot.sound] -/
#guard_msgs in #print axioms Fluctara.potential_factored

/-- info: 'Fluctara.potential_nonneg' depends on axioms: [propext, Classical.choice, Quot.sound] -/
#guard_msgs in #print axioms Fluctara.potential_nonneg

/-- info: 'Fluctara.potential_le' depends on axioms: [propext, Classical.choice, Quot.sound] -/
#guard_msgs in #print axioms Fluctara.potential_le

/-- info: 'Fluctara.potential_aligned' depends on axioms: [propext, Classical.choice, Quot.sound] -/
#guard_msgs in #print axioms Fluctara.potential_aligned

/-- info: 'Fluctara.rate_eq' depends on axioms: [propext, Classical.choice, Quot.sound] -/
#guard_msgs in #print axioms Fluctara.rate_eq

/-- info: 'Fluctara.rate_nonpos' depends on axioms: [propext, Classical.choice, Quot.sound] -/
#guard_msgs in #print axioms Fluctara.rate_nonpos

/-- info: 'Fluctara.rate_can_increase' depends on axioms: [propext] -/
#guard_msgs in #print axioms Fluctara.rate_can_increase
