# SCPN — Self-Consistent Phenomenological Network

The Self-Consistent Phenomenological Network is a 16-layer coupled oscillator framework that models neural synchronisation dynamics across biological, cognitive, and environmental timescales. It is the theoretical core of Fluctara's entrainment engine.

## Governing Equation

Each layer's phase evolves according to the **Unified Phase Dynamics Equation (UPDE)**, a stochastic Kuramoto-type ODE:

$$\frac{d\theta_n}{dt} = \Omega_n

+ \sum_{m=1}^{16} K_{nm} \sin(\theta_m - \theta_n)
+ F \cos(\theta_n)
+ \eta_n(t)$$

where:

|             |                                                          |
|-------------|----------------------------------------------------------|
| $\theta_n$  | Phase of layer *n* (radians).                            |
| $\Omega_n$  | Natural frequency of layer *n* (rad/s). See table below. |
| $K_{nm}$    | Inter-layer coupling coefficient (16 × 16 matrix).       |
| $F$         | External field pressure (default 0.1).                   |
| $\eta_n(t)$ | White noise perturbation (amplitude 0.05 by default).    |

The solver is an **Euler–Maruyama** stochastic integrator with a default timestep of $dt = 0.01$ s, implemented in `fluctara-rs/crates/fluctara-physics/src/upde.rs` with pre-allocated scratch arrays for zero-allocation execution.

## The 16 Layers

Every layer corresponds to a phenomenological oscillator spanning biological, cognitive, or environmental processes. Natural frequencies are sourced from `src/fluctara/scpn/parameters.py`.

| \#  | Name                 | $\Omega_n$ (rad/s) | Hz (approx.) | Domain                                 |
|-----|----------------------|--------------------|--------------|----------------------------------------|
| L1  | Quantum Biological   | 1.329              | 0.21         | Sub-cellular quantum coherence effects |
| L2  | Neurochemical        | 251.327            | 40.0         | Gamma-band neural oscillation          |
| L3  | Genomic-Epigenetic   | 0.628              | 0.10         | Gene expression timescales             |
| L4  | Cellular Synchrony   | 31.416             | 5.0          | Theta-band intercellular coupling      |
| L5  | Intentional Frame    | 6.283              | 1.0          | Voluntary attention rhythm             |
| L6  | Gaian Embodiment     | 49.199             | 7.83         | Schumann resonance fundamental         |
| L7  | Geometrical-Symbolic | 3.142              | 0.50         | Symbolic/spatial processing            |
| L8  | Cosmic Information   | 0.105              | 0.017        | Ultra-slow cosmic-scale oscillation    |
| L9  | Memory Manifold      | 1.571              | 0.25         | Memory consolidation rhythm            |
| L10 | Identity Manifold    | 0.942              | 0.15         | Self-model update cycle                |
| L11 | Noospheric-Cultural  | 0.209              | 0.033        | Collective information dynamics        |
| L12 | Ecological-Gaian     | 0.042              | 0.007        | Ecosystem-scale oscillation            |
| L13 | Source-Field         | 0.013              | 0.002        | Ultra-low frequency field              |
| L14 | Transdimensional     | 0.006              | 0.001        | Boundary-condition oscillator          |
| L15 | Consilium            | 0.003              | 0.0005       | Integrative consilience layer          |
| L16 | The Director         | 0.991              | 0.158        | Cybernetic closure controller          |

## Coupling Matrix Construction

The 16 × 16 coupling matrix $K_{nm}$ determines inter-layer interaction strength. It is built in three stages (`src/fluctara/scpn/parameters.py`):

**Stage 1 — Exponential decay baseline:**

$$K_{nm}^{(0)} = 0.45 \cdot \exp(-0.3 \cdot |n - m|)$$

This creates a nearest-neighbour bias: adjacent layers couple strongly, distant layers weakly.

**Stage 2 — Calibration anchor overrides:**

Specific layer pairs receive empirically calibrated coupling values that override the baseline:

| Pair    | $K_{nm}$ |
|---------|----------|
| L1 ↔ L2 | 0.302    |
| L2 ↔ L3 | 0.201    |
| L3 ↔ L4 | 0.252    |
| L4 ↔ L5 | 0.154    |

**Stage 3 — Cross-hierarchy bridge couplings:**

| Bridge   | $K_{nm}$ | Purpose                        |
|----------|----------|--------------------------------|
| L1 ↔ L16 | 0.05     | Quantum–Director feedback loop |
| L5 ↔ L7  | 0.15     | Intentional–Symbolic bridge    |

The matrix is then symmetrised ($K_{nm} = K_{mn}$) and the diagonal is zeroed ($K_{nn} = 0$).

## Kuramoto Order Parameter

The global synchronisation state is measured by the **Kuramoto order parameter**:

$$R \, e^{i\Psi} = \frac{1}{N} \sum_{n=1}^{N} e^{i\theta_n}$$

where $R \in [0, 1]$ is the **coherence magnitude**:

+ $R \approx 0$: Incoherent — phases are uniformly distributed.
+ $R \approx 1$: Fully synchronised — all layers phase-locked.

Fluctara treats $R > 0.95$ as **theurgic mode** — the system has achieved maximal entrainment coherence.

## SEC Functional

The Sustainable Ethical Coherence (SEC) functional is a numerical score of the model's phases. It does not guarantee stability. It is computed in `fluctara-rs/crates/fluctara-physics/src/sec_functional.rs`.

$$V(\boldsymbol{\theta}) = V_{\text{coupling}}

+ V_{\text{frequency}} + V_{\text{entropy}}$$

**Coupling potential:**

$$V_{\text{coupling}} = \sum_{n,m} K_{nm} \left[1 - \cos(\theta_n - \theta_m)\right]$$

**Frequency deviation penalty:**

$$V_{\text{frequency}} = \lambda_\omega \sum_n \left(\dot{\theta}_n - \omega_n\right)^2$$

**Phase entropy term:**

$$V_{\text{entropy}} = \lambda_S \left[\ln B + \sum_{b=1}^{B} p_b \ln p_b\right]$$

where $p_b$ is the share of phases in bin $b$ of a histogram with $B = 16$ bins, plus $10^{-12}$ so that the logarithm is defined.

Default weights: $\lambda_\omega = 0.1$, $\lambda_S = 0.01$.

The **coherence score** is derived from normalised $V$:

$$V_{\text{norm}} = \min\left(1, \max\left(0, \frac{V}{V_{\max}}\right)\right), \qquad
\text{CoherenceScore} = 1 - V_{\text{norm}}$$

where $V_{\max} = 2 \sum_{n,m} K_{nm}$ bounds the coupling term. The other two terms can exceed it.

### What is proved

`formal/lean/CouplingPotential.lean` contains proofs, checked by Lean in CI, about the coupling term alone:

+ its factored form, which the engine evaluates, equals the sum over pairs;
+ it lies between 0 and $V_{\max}$ when no coupling is negative, and it is 0 when all phases are equal;
+ with symmetric couplings and **equal** natural frequencies, it never increases along the noise-free coupled flow;
+ with different natural frequencies it can increase. The proof gives an example with two oscillators.

The layers of the catalogue have different natural frequencies and the solver adds noise, so the third statement does not apply to them. A negative $dV/dt$ describes the last step only; it does not show that the model converges.

## L16 Director Closure

Layer 16 (The Director) implements cybernetic closure over the SSGF engine, defined in `fluctara-rs/crates/fluctara-physics/src/l16_closure.rs`.

**PI controllers** with anti-windup regulate three cost-term weights ($\lambda_7, \lambda_8, \lambda_{10}$):

$$u(t) = K_p \cdot e(t) + K_i \int_0^t e(\tau)\,d\tau$$

Integral is clamped to $[-10, +10]$; output bounded to $[0.01, 10.0]$. For the weights the error is the cost itself (reverse acting, setpoint 0), so a weight rises while its cost persists. The weights are reported as suggestions; the SSGF engine keeps its configured cost weights.

**H_rec Lyapunov candidate** monitors attractor alignment + predictive error + entropy flux. If $H_{\text{rec}}$ rises for $K$ consecutive steps, the Director applies **refusal rules**:

1. Learning rate $\text{lr}_z \leftarrow 0.5 \cdot \text{lr}_z$
2. Step size $D_\theta \leftarrow 0.8 \cdot D_\theta$
3. Delay $\tau_d \leftarrow 1.2 \cdot \tau_d$

A **PLV (Phase Locking Value) gate** prevents L7/L9 writes unless sustained PLV exceeds the configured threshold (default window: 60–120 samples).

## SCPN → Audio Mapping

The `SCPNBridge` (in `src/fluctara/scpn/`) translates SCPN state into audio synthesis parameters:

| Audio parameter | SCPN source          | Formula                                                                     |
|-----------------|----------------------|-----------------------------------------------------------------------------|
| Beat frequency  | L2 phase velocity    | $\text{beat\_hz} = \text{clamp}(|\Delta\theta_2| \times 10,\; 0.5,\; 40.0)$, with $\Delta\theta_2$ the last step taken on the circle (wrapped into $[-\pi, \pi]$) |
| Brainwave band  | Derived from beat_hz | delta \< 4, theta 4–8, alpha 8–13, beta 13–30, gamma \> 30                  |
| Spatial angle   | L7 phase             | $(\theta_7 \times 57.2958) \bmod 360°$                                      |
| Theurgic mode   | Global $R$           | Activated when $R > 0.95$                                                   |

## Compiled Conduction-Delayed Kuramoto-Sakaguchi-PRC (`CompiledKuramotoV1`)

Alongside the unforced 16-layer UPDE, Fluctara provides a data-compiled oscillator solver (`fluctara-rs/crates/fluctara-physics/src/compiled_kuramoto.rs`, `src/fluctara/scpn/kuramoto_compiler.py`) exposed via account-isolated `POST /api/v1/scpn/compile`, `/ws/scpn` (`"action": "compile"`), PyO3 `RustCompiledKuramoto`, and WebAssembly `WasmCompiledKuramoto`:

$$\mathrm{d}\theta_i = \Biggl[\omega_i + \sum_{e \in \mathcal{E}_i} K_e \sin\bigl(\theta_{j(e)}(t - \tau_e) - \theta_i(t) - \alpha_e^0\bigr) + \sum_{m=1}^{M} 2\,u_m(t)\,g_{im}\,\mathcal{Z}_i(\theta_i)\,\cos\bigl(\psi_m(t) - \phi_{im}\bigr) + \sum_{k=1}^{K_{\text{obs}}} H_{ik}\,q_k(t)\,\sin\bigl(\hat{\theta}_k(t) + \omega_k \hat{\tau}_{\text{lat},k} - \theta_i(t)\bigr)\Biggr]\mathrm{d}t + \sigma_i\,\mathrm{d}W_i$$

+ **Winfree infinitesimal Phase Response Curves (iPRCs):** External periodic perturbations $2\,u_m(t)\cos(\psi_m(t) - \phi_{im})$ enter multiplicatively through $\mathcal{Z}_i(\theta_i)$ (Winfree, *J. Theor. Biol.* 16:15–45, 1967; Tass, *Biol. Cybern.* 89:81–88, 2003), supporting both non-negative monophasic Type-I SNIC excitability $\mathcal{Z}_{\text{I}}(\theta_i) = 1 - \cos\theta_i \ge 0$ (Ermentrout, *Neural Comput.* 8:979–1001, 1996) and biphasic Type-II resonator sensitivity $\mathcal{Z}_{\text{II}}(\theta_i) = -\sin\theta_i \in [-1, 1]$ (Hansel, Mato & Meunier, *Neural Comput.* 7:307–337, 1995), each normalised to unit first-order secular locking gain $u_m g_{im}$.
+ **Exact circular delay ring, linear interpolation bound & CSR sweep:** Each oscillator maintains a bounded circular history of $(\sin\theta_j, \cos\theta_j)$ samples, so delayed interactions read $\theta_j(t - \tau_e)$ even when external actuation locks node $j$ away from $\omega_j$. Fractional-step delays linearly interpolate adjacent unit-circle samples without per-edge `hypot` renormalisation, introducing a bounded chord shrinkage of at most $1 - \cos(\omega_j \Delta t / 2)$ (about $0.79\,\%$ at $40\text{ Hz}$ and $\Delta t = 1\text{ ms}$). With precomputed $(A_e, B_e) = K_e(\cos\alpha_e^0, \sin\alpha_e^0)$, one stochastic Heun step evaluates drift twice ($2N$ `libm::sincos` evaluations plus $\mathcal{O}(|\mathcal{E}|)$ arithmetic).
+ **Cross-target bit determinism:** Pure-Rust `libm` operations combined with a seeded 128-bit `Pcg64Mcg` generator and Marsaglia polar normal sampler produce identical IEEE-754 `f64` phase vectors across native `x86_64`, PyO3, and `wasm32-unknown-unknown`.
+ **Provenance and scope boundary:** Default compilations load the SHA-256-verified 16-parcel cortico-thalamo-autonomic prior (`src/fluctara/scpn/data/neuro_autonomic_connectome_prior_v1.json`, flagged `illustrative: true`) and versioned frequency recipe (`klimesch-1999-genus-smr-hrv.v1`). Typed frequency numbers remain user-entered model anchors (`calibrated: false`); `calibrated: true` is attested in `program_sha256` only when both `PUR-PERSONALISE` and `PUR-BIOMETRIC` permit use and the server binds an account-owned `CalibrationPassport` (`passport_sha256`) carrying both `measured_eeg` IAF (`iaf_source_record_id`) and `measured_hrv_sweep` breathing resonance (`breath_resonance_source_record_id`). Undirected connectivity estimators (`wpli`, `icoh`) enforce symmetric empirical shrinkage, whereas Phase Slope Index (`psi`) permits directed coupling. Objectives (`phase_synchronisation`, `cluster_desynchronisation` with bounded STDP) describe mathematical oscillator dynamics only and do not constitute physiological measurements or clinical treatments.

### Non-Isolated Polyglot Smoke & Parity Timings (`physics_bench` & WebAssembly)

Measured on a shared dual-socket Intel Xeon E5-2640 @ 2.50 GHz server (`rustc 1.98.1`, `wasm-pack` release profile, Node.js `v24.22.3` V8, **non-isolated host** — recorded as functional scaling and cross-target parity evidence rather than isolated core-pinned latency claims):

| Graph topology ($N$ oscillators, $|\mathcal{E}|$ delayed edges) | Native `x86_64` (`Criterion`) | WebAssembly (`wasm32-unknown-unknown` V8) |
|-----------------------------------------------------------------|-------------------------------|-------------------------------------------|
| $N = 16$, sparse prior ($142$ edges)                            | `10.55 µs / step`             | `13.48 µs / step`                         |
| $N = 16$, dense ($240$ edges)                                   | `16.47 µs / step`             | `21.80 µs / step`                         |
| $N = 64$, sparse ($640$ edges)                                  | `66.15 µs / step`             | `63.92 µs / step`                         |
| $N = 64$, dense ($4,032$ edges)                                 | `222.37 µs / step`            | `263.53 µs / step`                        |

## Source Files

| Component                   | Location                                                                     |
|-----------------------------|------------------------------------------------------------------------------|
| UPDE integrator             | `fluctara-rs/crates/fluctara-physics/src/upde.rs`                            |
| Compiled Kuramoto-PRC       | `fluctara-rs/crates/fluctara-physics/src/compiled_kuramoto.rs`               |
| Kuramoto protocol compiler  | `src/fluctara/scpn/kuramoto_compiler.py`                                     |
| Kuramoto reference solver   | `src/fluctara/scpn/kuramoto_reference.py`                                    |
| Connectome structural prior | `src/fluctara/scpn/data/neuro_autonomic_connectome_prior_v1.json`            |
| Layer parameters            | `src/fluctara/scpn/parameters.py`                                            |
| Coupling matrix             | `src/fluctara/scpn/parameters.py`                                            |
| SEC functional              | `fluctara-rs/crates/fluctara-physics/src/sec_functional.rs`                  |
| L16 closure                 | `fluctara-rs/crates/fluctara-physics/src/l16_closure.rs`                     |
| SCPN bridge (Python)        | `src/fluctara/scpn/`                                                         |
| SCPN knowledge layer        | `src/fluctara/scpn/knowledge.py`                                             |
