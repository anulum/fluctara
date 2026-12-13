<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Native physics contracts
-->

# Native physics contracts

The fluctara-physics crate contains experimental coupled-phase models, PI closure, descriptive functionals and legacy geometry helpers. Successful execution establishes a numerical result under caller-owned assumptions. Model scores and historic healing or consciousness names do not establish a biological mechanism, treatment effect, physical stability or device qualification.

Library rustdoc specifies every exported field and method, including callable examples. This reference describes the same boundaries for users of the native crate and its Python delegates.

## Units and catalogue

Phase is radians and dt is simulation seconds. `OMEGA_N` gives sixteen model angular rates in radians per second; these are angular rates, not hertz. Layer labels identify an experimental catalogue rather than measured anatomical frequencies. UPDE coupling and field pressure contribute angular-rate terms; its noise amplitude multiplies sqrt(dt).

`build_knm_matrix` constructs a symmetric sixteen-by-sixteen matrix with zero diagonal. The distance baseline is `0.45*exp(-0.3*distance)`. Four catalogue anchors replace entries; two cross-hierarchy entries also replace the baseline. The SCPN Python parameters builder uses this same catalogue. The separate Python healing simulator has a different historical matrix builder; it must not be assumed identical.

## UPDE stepping and random state

UPDEState owns phases, simulation time, global order R and a step counter. new accepts any vector length, starts time/count at zero and computes R. Empty phases give `R=0`; non-finite phases can give NaN. `compute_order_parameter` recomputes R without validating phases. random(n) creates n phases using a clock-derived seed.

UPDEStepper accepts fixed sixteen-rate/matrix parameters without checking their finiteness, dt, field pressure or noise sign. Callers must supply finite parameters and finite nonnegative dt. step explicitly refuses phase lengths other than sixteen, non-finite phases, and non-finite or negative dt (before computing sqrt(dt) or advancing the RNG). It does not validate time/count or other parameter state; an invalid coupling, rate, pressure or noise parameter can produce an Ok snapshot with non-finite results.

Heun is enabled by default. It evaluates original and Euler-predicted drift, averages them and reuses the same additive noise increment. The legacy Euler option uses one drift evaluation. Neither option supplies a universal error-halving, convergence or stability guarantee for arbitrary parameters.

step leaves the input snapshot unchanged, advances the stepper RNG, wraps phases to [0,TAU), adds dt to time and increments the counter. run repeatedly advances a cloned snapshot and stops at the first error. Zero steps return its exact clone without validation or random draws. RNG state persists across calls.

SimpleRng exposes deterministic xorshift64 seeding; zero uses a fixed replacement seed. `next_f64` uses 53 high bits in [0,1). Box-Muller caches its second normal variate; drawing integers does not clear that cached value. It is not a cryptographic generator. UPDEStepper constructors choose clock seeds and do not expose caller-seed replay.

## L16 closure and PI state

PIState stores setpoint, gains, integral, clamp bounds, last error and whether it is reverse acting. `pi_step` integrates `error*dt`, where the error is `setpoint-measured`, or `measured-setpoint` for a reverse-acting controller (`PIState::reverse`), clamps the integral, computes proportional/integral output and clamps it. Defaults use integral bounds [-10,10] and output bounds [0.01,10]. Zero error therefore returns 0.01. Callers supply finite values and ordered non-NaN bounds; invalid clamp bounds panic.

L16Controller has mutable public state. new accepts dimensions, windows, threshold and refusal factors without validation. Defaults use `N=16`, PLV threshold 0.6, PLV window 10 and `H_rec` window 5. Lambda controllers are reverse acting toward zero cost with gains (0.3,0.03), so a weight grows while its cost persists; `nu_star` targets 0.5 with gains (0.5,0.05). Until 2026-11-19 the lambda controllers were direct acting, so a nonnegative cost always gave a negative error and every lambda stayed at the 0.01 floor. The lambdas are suggestions: `SSGFEngine` does not apply them to its cost weights.

`compute_h_rec` does not change state. Matrices are flattened column-major. The full path iterates over `k = min(eigvecs_cols, phi_cols)` columns and `rows = min(N, eigvecs.len()/eigvecs_cols, phi_target.len()/phi_cols)` rows using each matrix's own column-major row stride (permissive indexing, not exact shape validation). It sums squared matrix alignment, `1-clamp(R,0,1)`, sine/cosine phase variance over finite phase lanes, `max(0,0.72-p_h1)` and `0.01*max(0,h_frob)`, then floors at zero. Non-finite `r_global` and `p_h1` fail closed to `r=0` and `h1_deficit=0.72`. Every non-finite `(eigvecs, phi_target)` entry pair, non-finite `theta` lane and non-finite `h_frob` fails closed by adding `L16Controller::NONFINITE_ENTRY_PENALTY` (`1.0`) per corrupted item rather than scoring as zero error. A finite misalignment whose square `(ev - pt)^2`, or whose sum with the other terms, overflows `f64` saturates the full path to `f64::MAX`, so a larger finite misalignment never scores lower than a smaller one and a rising score keeps the refusal engaged.

Empty matrices or zero column counts use a fallback consisting of `1-clamp(R,0,1)`, the H1 deficit and `L16Controller::NONFINITE_ENTRY_PENALTY` (`1.0`) for each non-finite `theta` lane, floored at zero. Finite `theta` entries and `h_frob` are ignored on that fallback path (so the finite simplified example `compute_h_rec(&[], &[], 0, &[], 0, 0.8, 0.5, 100.0)` returns `0.42`). Finite inputs whose relevant arithmetic does not overflow are preserved bit-identically. Neither path proves a Lyapunov property or authorises physical actuation.

`update_plv` retains at most the configured sample window and returns its mean. Values and thresholds are unchecked; callers supply finite PLV in [0,1]. `plv_gate_open` requires a nonempty buffer and a mean strictly greater than the threshold. Equality is closed. A zero window discards samples and returns zero.

`check_refusal` warms after at least window+1 history values, then tests window-1 strict increases among the last window values. Repeated positive checks increment `refusal_count` again. A negative warmed check resets factors; insufficient history returns false without resetting previous state. Windows 0/1 make the warmed comparison vacuous. step caps `H_rec` history at 100 entries, so windows `>=100` cannot warm through ordinary stepping. Use windows from 2 through 99 and bounded counters for the intended comparison.

step stores the candidate, retains history, updates PLV/gate/refusal, then updates four PI weights and returns a snapshot. Refusal factors are computational suggestions, not a physical stop mechanism or output authorisation.

## SEC functional and history

SECFunctional owns a fixed sixteen-layer matrix/rate catalogue, unchecked penalty weights and previous aggregate V. Intended callers supply sixteen finite phases, finite nonnegative matrix/weights, finite rates and finite positive dt. Constructors do not enforce these parameter conditions.

With sixteen phases, `coupling_potential` is `sum(K*(1-cos(theta_n-theta_m)))`, floored at zero. For shorter vectors, the trigonometric subtraction uses only the available prefix but the baseline stays the entire sum(K). Entries beyond sixteen are ignored by this term.

`frequency_penalty` uses the common prefix of current/previous phases up to sixteen. Without previous phases it returns zero. It wraps each phase difference into (−π, π], divides it by max(dt,1e-12) and penalises angular-rate deviations, so a step across the 0/2π wrap counts as the short way round (valid while |ω·dt| < π); until 2026-11-19 the raw difference read as a jump of nearly −2π/dt and produced large penalties.

`entropy_term` wraps every supplied phase into a histogram with max(length,8) bins. It returns `lambda_entropy*(ln(bins)-H)`, where `H=-sum(p*ln(p))` and 1e-12 is added to each normalised bin count. It uses all input entries, including beyond sixteen. This is an entropy deficit, not the older negative-log formula or thermodynamic entropy. The histogram epsilon can produce a tiny negative deficit; raw V has no unconditional zero floor.

evaluate refuses non-finite phases in either entire slice, including unused tails, before updating history. It does not reject wrong lengths or invalid parameters. Empty phases return Ok with NaN global order. A non-finite aggregate falls back to `v_max`; individual raw terms can remain non-finite.

`v_max=max(2*sum(K),1e-12)` is a coupling-derived normalisation heuristic, not an upper bound on frequency and entropy. Normalised V is clamped to [0,1]; `coherence_score` is 1-normalised V. These are model transforms.

dV/dt uses the previous successful aggregate evaluation of this object, independently of the supplied previous phase vector. First evaluation and non-finite derivative estimates return zero. `is_stable` compares `dV/dt<=tolerance` only; a true result does not prove stability. `critical_coupling` is a frequency-dispersion heuristic, not an empirically qualified threshold.

## Historical healing model

HealingKuramoto starts sixteen phases at zero with unit target weights, the canonical `build_knm_matrix` coupling (including zero-based calibration anchors and cross-hierarchy overrides `L1↔L16 = 0.05` and `L5↔L7 = 0.15`), and the healing model's own narrow-band angular rates (`1.329 … 0.991 rad/s`). Those rates belong to the healing model itself rather than `OMEGA_N`, and are shared identically by `fluctara.coherencehealing.CoherenceHealingSimulator` alongside its deterministic 64-bit LCG seeding. `randomise_phases(seed)` deterministically replaces phases using that LCG without changing weights. `set_phases(phases)` validates that the slice contains exactly sixteen finite radian entries and wraps them into `[0, TAU)` without mutating prior state on refusal; `RustHealingKuramoto.set_phases` translates validation errors to `ValueError` so hydrated persisted sessions resume on the native engine across restarts. `set_target_weights` replaces only the provided prefix up to sixteen; shorter slices retain the rest, longer slices are truncated and inputs are unchecked.

step performs simultaneous Euler drift with unchecked dt and wraps phases. Its `biometric_coherence` argument is ignored. phi is a phase order parameter; `theurgic_mode` means `phi>=0.95`. `alpha_heal=1+0.8*phi`, multiplied by 1.75 at that threshold and capped at 3.15. `vibrana_strength=0.3+0.7*phi`. These are historic heuristic names, not measured healing, biological acceleration or field strength.

`layer_coherences` are `phi*weight/max(1,max_weight)`. Arbitrary negative or non-finite weights do not guarantee values in [0,1]. The Python session layer separately owns authenticated session state, persistence and additional model fields; its output must not be treated as the native step result or as a biomarker.

## Legacy CGP geometry

The native `ecliptic_longitude` helper accepts lowercase mercury, venus, earth, mars, jupiter, saturn, sun and moon. Unsupported names return None. It accepts Julian days relative to J2000 and returns degrees: circular heliocentric planet estimates, a low-precision Sun estimate or mean lunar longitude. Non-finite dates are unchecked. It does not compute the chart's apparent geocentric positions.

Python `fluctara.cosmic.cgp.ecliptic_longitude` uses the chart ephemeris instead of this legacy export. Traditional interpretations and octave mappings are separate from astronomical position data.

`angular_separation` returns the shorter unsigned angular difference in [0,180] degrees for finite input. Non-finite input yields NaN. `planetary_frequency_hz` converts period days to seconds and shifts the reciprocal by octaves into [100,1000] Hz. A 365.256-day period gives about 136.10 Hz.

Frequency callers must supply a period whose seconds are finite and positive and whose reciprocal is finite. Native Rust and the raw compiled export return NaN for invalid seconds or an overflowing reciprocal, before entering the octave loops. The public Python facade raises ValueError before selecting either backend. Representable subnormal seconds and finite reciprocals remain accepted; valid octave results are unchanged. This arithmetic transposition does not describe a frequency emitted by a planet or a biological effect.

## Python delegates and benchmark workload

fluctara-python registers the native UPDE, L16 and SEC classes and legacy scientific helpers. The direct UPDE run delegate reconstructs time/count from zero for each call while retaining its stepper RNG. SCPNBridge separately adds returned time/count to its cumulative Python state, checks constructor scalars and phase shape, and requires positive step counts.

The L16 Python step delegate currently supplies empty matrix inputs and therefore uses the candidate fallback. SEC delegates preserve the object's aggregate history. Caller checks in a Python facade do not make every native constructor validated.

The Criterion `upde_step_16_layers` workload repeatedly steps one fixed sixteen-phase snapshot with the same mutable stepper and discards each result. It advances RNG state but does not feed the result into a trajectory. This reference makes no new benchmark timing or cross-language speed claim.
