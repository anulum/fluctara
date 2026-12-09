<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Native SSGF contracts
-->

# Native SSGF contracts

## Build and scope

The fluctara-ssgf crate owns numerical geometry, phase updates, costs, spectral scratch and proposed audio intent. Rustdoc documents its entire public library and deny(missing_docs) rejects undocumented additions. Build its reference and exercise its existing native cases and compiling examples from fluctara-rs:

```sh
cargo doc --locked -p fluctara-ssgf --no-deps
cargo test --locked -p fluctara-ssgf
cargo clippy --locked -p fluctara-ssgf --all-targets -- -D warnings
```

SSGF is an experimental model. Neither a cost, a coherence value, a gate nor an audio mapping establishes physiological measurement, delivered output, consciousness, safety or efficacy. See [SSGF computation and transport](../theory/ssgf.md) for the separate authenticated application contract.

## Storage and decoder layout

NodeSpace::new(n) allocates n phases, n eigenvalues, n protection flags, three n*n row-major matrices and n*(n-1)/2 Gram latents. Matrix eigenvectors occupy columns. Arrays start at zero, with a false mask. randomise(seed) replaces the latents, phases, identity target and mask; weights and eigenpairs remain unchanged.

Gram-softplus maps each upper-triangle pair in i-then-j order through the shipped piecewise softplus, mirrors it and sets the diagonal to zero. The name does not imply a Gram product or positive semidefinite matrix. For x>20 softplus returns x; for x<-20 it returns exact zero; at either threshold it uses ln(1+exp(x)). The derivative uses matching tail constants and an interior logistic expression.

RBF uses D=floor(z.len()/n), takes the first n*D coordinates as n points and ignores trailing coordinates. W[i,j]=exp(-distance^2/(2*sigma^2)), with a zero diagonal. D=0 makes the decoder zero its entire output, but its analytic gradient requires D>0 and panics otherwise. Provide positive finite sigma with a finite nonzero square and reciprocal, in the same model units as coordinates. The gradient uses that actual bandwidth, without a floor.

The outer-engine constructor still allocates Gram-shaped latents when decoder is exactly rbf. At n=16 its 120 entries become sixteen seven-dimensional points and eight unused trailing entries. A caller wanting D=8 must supply 128 point coordinates in ns.z before advancement. Every decoder string other than exactly rbf selects Gram. Changing stored configuration does not rebuild private engine components.

## Caller obligations

Use positive n<=16 for micro/outer engines; their trigonometric scratch has sixteen entries. Supply matching finite model state, omega with at least n entries, baseline k and decoded weights with at least n*n entries, n phases/eigenvalues/flags and complete n*n target/eigenvector arrays. Public mutation must preserve all dimensions. Constructors do not return validation errors; indexing, debug assertions, integer arithmetic or allocation can panic for invalid inputs.

The cost C7 short-array guard checks only 2*n entries, not the full basis shape; complete n*n arrays are still required. C10 expects exactly n flags when nonempty; oversized masks change its protected-count shortcut. Spectral eigenvector output requires exactly n*n entries. Public APIs are unchecked numerical primitives, and their early-return cases are not general input validation.

## Micro update and units

Phases are radians. Intrinsic frequencies, pressure and coupling coefficients are model-time rates/scales without physical calibration. dt_micro advances the micro engine; dt_outer advances PGBO/L16 separately. An outer step does not equate the two clocks.

The phase derivative combines baseline coupling, sigma_g*W coupling, optional pgbo_weight*H coupling and field_pressure*cos(theta); it is multiplied by dt_micro, and the seeded noise increment noise_amp*sqrt(dt_micro)*N(0,1) is added separately (Euler–Maruyama), so phase variance grows as noise_amp²·dt. Until 2026-11-19 the noise term sat inside the derivative, an increment of order noise_amp*dt_micro^(3/2) (a thousandth of the intended diffusion at dt_micro = 0.001). RNG advances even when noise is zero; phases wrap into [0,2*pi). Zero micro iterations leave phases untouched.

compute_order_parameter reads the entire supplied phase slice, independently of configured n; empty returns zero. compute_plv is the instantaneous abs(cos(theta[i]-theta[j])) proxy, returns one for antiphase and zero for a missing index. It is not a temporal phase-locking measurement or EEG observer, and the engine no longer feeds it to L16: for independent phases it averages 2/π ≈ 0.64, above the default 0.6 gate threshold. The engine instead passes the windowed phase-locking value of oscillators 6 and 8, |mean exp(i(θ6 − θ8))| over the last plv_window outer steps, which reads 1 for a pair locked at any offset and about 1/sqrt(plv_window) for independent phases.

## Spectral history

SpectralBridge computes I-D^(-1/2)*W*D^(-1/2) in borrowed scratch. Row degrees at or below 1e-12 produce zero rows and columns, including their diagonal. Callers supply finite symmetric nonnegative weights; those assumptions are not checked.

compute_eigenpairs writes caller outputs and returns unit. The Jacobi implementation uses at most fifty sweeps with a 1e-14 off-diagonal tolerance, without returning convergence status. It clamps all negative eigenvalues to zero, sorts ascending and stores the eigenvector history. First call makes the largest-magnitude component in each column positive for both gauge choices. Later Sign aligns each column by previous dot-product sign; None retains the solver signs. Neither handles basis rotations in degenerate eigenspaces.

fiedler_value reads index one, with zero for fewer than two values. spectral_gap reads index one divided by index two, with zero for fewer than three values or a denominator below 1e-12. It is not a ratio to the largest eigenvalue.

## Objective and gradients

CostBreakdown retains unweighted components and their CostWeights-weighted sum. The default coefficients are micro 1, C7 0.5, C8 0.3, C9 0.2, C10 0.4, graph 0.1, TCBO 0.3 and PGBO 0.05. Values are unvalidated dimensionless model quantities.

The components are 1-R; squared Fiedler-column target error; sin(theta[7]-circular_mean)^2/max(eigenvalue[1],1e-12); (row8_sum/n-1)^2; mean squared ordered cross-mask entries; graph Frobenius plus reciprocal-gap penalty; squared positive TCBO deficit; and PGBO squared Frobenius norm. Missing layer eight/nine inputs have their documented zero fallbacks. The explicit-probe C9 operation averages squared errors over the overlapping prefixes of W and probes; it ignores n and returns zero for empty overlap. The outer engine uses the row objective.

compute_costs fixes graph coefficients at 0.01 and 0.1 with an eigenvalue epsilon of 1e-8, TCBO threshold at 0.72 and PGBO coefficient at 0.01. The standalone graph regulariser substitutes a gap multiplier of one if fewer than two eigenvalues are supplied.

Standalone `gradient_analytic_gram` and `gradient_analytic_rbf` differentiate C9, C10 and the Frobenius term through the selected decoder, combining independent matrix partials for each symmetric edge (leaving eigenpair-dependent terms frozen and omitting explicit memory probes). Within `SSGFEngine`, `GradientMethod::Analytic` additionally includes exact first-order Hellmann–Feynman `C8` and Rayleigh–Schrödinger `C7` spectral partials through the normalised Laplacian `L = I − D^(-1/2) W D^(-1/2)` across non-degenerate eigenpairs (`|λ₁ − λ_k| > 1e-6`), so adapted `(c7, c8, c10)` weights directly steer latent geometry updates. Each step log reports `u_total_base_weights` (evaluated at fixed `cfg.cost_weights`) alongside `u_total` so objective reduction stays separable from weight changes. RBF returns a z-sized vector with zero trailing-coordinate gradients. Finite differences evaluate the caller's decoded loss twice per coordinate; z stays unchanged, but scratch ends at the last negative perturbation.

## Outer-cycle staging and limits

An outer step decodes W from current z, verifies matrix comparisons, computes PGBO from pre-micro phases, advances phases, computes eigenpairs and costs, updates z, applies L16 closure and adapts PGBO. It appends a cloned log and increments the counter. Costs and eigenpairs describe the pre-gradient W; W is decoded again on the next step. Audio reads current phases and last decoded spectral/PGBO state.

The L16 refusal result arrives after phase and latent updates and does not roll them back. W validity tests symmetry, negative entries and diagonal tolerances, without proving finiteness. Gate/validity flags cannot serve as physical-output authorization. By default (`apply_l16_weights: false`) the engine keeps fixed `cfg.cost_weights` bit-identically; enabling `apply_l16_weights: true` applies bounded L16 PI outputs `(lambda7, lambda8, lambda10)` into active `c7/c8/c10` weights clamped within `[0.01, 10.0]` with first-order slewing (`0.25`) and refusal damping (`0.5` pull toward base weights whenever `H_rec` rises). Active weights and latest lambdas are exposed via `SSGFEngine::active_cost_weights`, `GET /api/v1/ssgf/weights`, and `/ws/ssgf` `{"action": "weights"}`.

run(n_outer) performs exactly that many steps and allocates a returned log vector as well as retaining internal clones. Zero returns an empty vector; prior logs persist. Native max_outer_steps is stored without enforcement. tcbo_enabled is stored but unused by this orchestrator: injected TCBO values, costs and strict p_h1>0.72 gates still apply. set_tcbo_p_h1 stores its scalar verbatim and runs no observer.

## Audio and transport boundary

AudioMapping proposes beat_hz=0.5+39.5*abs(cos(theta[1])), pulse_hz=1+19*abs(cos(theta[3])) and wrapped theta[6] in degrees. Missing layers use 10 Hz, 6 Hz and zero-degree fallbacks. The band label uses beat thresholds 4, 8, 12 and 30 Hz; it does not classify measured EEG. Intensity equals the model order parameter. Density counts all W entries above 0.01 divided by max(n*(n-1),1), and arbitrary public matrix mutation can make it exceed one.

High coherence requires the TCBO gate and R>0.95. The resulting factor 1.75 (otherwise 1) is proposed intent; no gain is applied here. The native crate has no device receipt or renderer.

Python wraps the compiled RustSSGFEngine; there is no Python numerical substitute. Its current initialisation selects Gram at n=16, validates its exposed transport parameters and imposes a separate 200-cumulative-step session cap. REST/account and connection-local WebSocket lifetimes, authentication and unavailable-native errors remain those in the [transport reference](../theory/ssgf.md). This documentation does not change those contracts, wire fields, installed extension or runtime state.

## Benchmarks and recovery

Criterion uses model fixtures, reused scratch and stateful engine samples that accumulate logs. Gram gradients use 120 pair coordinates; the RBF gradient fixture uses 128 point coordinates. DEADLINE labels do not certify deadlines. Existing dated native/Python observations in the transport reference remain historical observations of their recorded kernels and shared host; documentation changes do not establish new timing, capacity or causal performance results.

There is no state migration. Changing documentation and its compile-time lint does not require rebuilding the installed application extension or restarting transient sessions. Reproduce API examples with the crate tests above. Preserve exact kernel/configuration when numerical replay is required; source rollback follows a reviewed forward commit.
