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

- $R \approx 0$: Incoherent — phases are uniformly distributed.
- $R \approx 1$: Fully synchronised — all layers phase-locked.

Fluctara treats $R > 0.95$ as **theurgic mode** — the system has achieved maximal entrainment coherence.

## SEC Functional — Lyapunov Stability

The Sustainable Ethical Coherence (SEC) functional provides a Lyapunov stability guarantee for the SCPN dynamics. It is computed in `fluctara-rs/crates/fluctara-physics/src/sec_functional.rs`.

$$V(\boldsymbol{\theta}) = V_{\text{coupling}}
  + V_{\text{frequency}} + V_{\text{entropy}}$$

**Coupling potential:**

$$V_{\text{coupling}} = \sum_{n,m} K_{nm} \left[1 - \cos(\theta_n - \theta_m)\right]$$

**Frequency deviation penalty:**

$$V_{\text{frequency}} = \lambda_\omega \sum_n \left(\dot{\theta}_n - \omega_n\right)^2$$

**Phase entropy term:**

$$V_{\text{entropy}} = -\lambda_S \sum_n \log(p_n + \varepsilon)$$

where $p_n$ is the phase histogram probability and $\varepsilon$ is a small constant preventing log singularity.

Default weights: $\lambda_\omega = 0.1$, $\lambda_S = 0.01$.

The **coherence score** is derived from normalised $V$:

$$V_{\text{norm}} = \frac{V}{V_{\max}}, \qquad
\text{CoherenceScore} = 1 - V_{\text{norm}}$$

where $V_{\max}$ is the worst-case potential (all phases $\pi$ apart). Stability requires $dV/dt \leq 0$.

## L16 Director Closure

Layer 16 (The Director) implements cybernetic closure over the SSGF engine, defined in `fluctara-rs/crates/fluctara-physics/src/l16_closure.rs`.

**PI controllers** with anti-windup regulate three cost-term weights ($\lambda_7, \lambda_8, \lambda_{10}$):

$$u(t) = K_p \cdot e(t) + K_i \int_0^t e(\tau)\,d\tau$$

Integral is clamped to $[-10, +10]$; output bounded to $[0.01, 10.0]$.

**H_rec Lyapunov candidate** monitors attractor alignment + predictive error + entropy flux. If $H_{\text{rec}}$ rises for $K$ consecutive steps, the Director applies **refusal rules**:

1.  Learning rate $\text{lr}_z \leftarrow 0.5 \cdot \text{lr}_z$
2.  Step size $D_\theta \leftarrow 0.8 \cdot D_\theta$
3.  Delay $\tau_d \leftarrow 1.2 \cdot \tau_d$

A **PLV (Phase Locking Value) gate** prevents L7/L9 writes unless sustained PLV exceeds the configured threshold (default window: 60–120 samples).

## SCPN → Audio Mapping

The `SCPNBridge` (in `src/fluctara/scpn/`) translates SCPN state into audio synthesis parameters:

| Audio parameter | SCPN source          | Formula                                                                     |
|-----------------|----------------------|-----------------------------------------------------------------------------|
| Beat frequency  | L2 phase velocity    | $\text{beat\_hz} = \text{clamp}(|\dot{\theta}_2| \times 10,\; 0.5,\; 40.0)$ |
| Brainwave band  | Derived from beat_hz | delta \< 4, theta 4–8, alpha 8–13, beta 13–30, gamma \> 30                  |
| Spatial angle   | L7 phase             | $(\theta_7 \times 57.2958) \bmod 360°$                                      |
| Theurgic mode   | Global $R$           | Activated when $R > 0.95$                                                   |

## Source Files

| Component            | Location                                                    |
|----------------------|-------------------------------------------------------------|
| UPDE integrator      | `fluctara-rs/crates/fluctara-physics/src/upde.rs`           |
| Layer parameters     | `src/fluctara/scpn/parameters.py`                           |
| Coupling matrix      | `src/fluctara/scpn/parameters.py`                           |
| SEC functional       | `fluctara-rs/crates/fluctara-physics/src/sec_functional.rs` |
| L16 closure          | `fluctara-rs/crates/fluctara-physics/src/l16_closure.rs`    |
| SCPN bridge (Python) | `src/fluctara/scpn/`                                        |
| SCPN knowledge layer | `src/fluctara/scpn/knowledge.py`                            |
