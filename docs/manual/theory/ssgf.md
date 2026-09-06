# SSGF — Spectral Sampling Gradient Field

The Spectral Sampling Gradient Field engine maintains numerical stability across the micro- and macro-timescales of the SCPN dynamics. It operates as a bridge between fast Kuramoto phase updates and slow spectral topology evolution.

Implementation lives in `fluctara-rs/crates/fluctara-ssgf/src/`.

## Architecture

The SSGF pipeline consists of five cooperating subsystems:

1.  **NodeSpace** — Pre-allocated state container holding phase vectors, coupling weights, and cost accumulators. All memory is reserved at initialisation to avoid allocation during real-time computation.

2.  **Decoder** — Transforms latent coordinates $z$ into a weight matrix $W$ via one of two strategies:

    - **Gram-softplus:** $W = \text{softplus}(z z^\top)$ — smooth, differentiable, guarantees non-negative weights.
    - **RBF (radial basis function):** Gaussian kernel over pairwise distances in latent space.

3.  **MicroCycleEngine** — Fast inner-loop that performs Kuramoto phase updates with geometry feedback and PGBO coupling:

    $$\Delta\theta_n = \Omega_n \cdot dt
      + \sum_m W_{nm} \sin(\theta_m - \theta_n) \cdot dt
      + \text{geometry\_feedback}_n
      + \text{pgbo\_coupling}_n$$

    Typically runs 10–100 iterations per macro step.

4.  **SpectralBridge** — Computes the normalised graph Laplacian of the weight matrix and extracts eigenpairs via the Jacobi eigenvalue method:

    $$L_{\text{norm}} = I - D^{-1/2} W D^{-1/2}$$

    Key observables:

    - **Fiedler value** $\lambda_2$ — smallest non-zero eigenvalue of the Laplacian. Measures algebraic connectivity; larger values indicate a more tightly coupled network.
    - **Spectral gap** $\lambda_2 / \lambda_{\max}$ — normalised gap indicates separation between coherent and incoherent modes.
    - **Gradient normalisation** — scales weight updates to prevent exploding gradients at high connectivity.

5.  **CostEngine** — Evaluates 8 cost terms that drive the optimiser:

    | Term                | Description                                                     |
    |---------------------|-----------------------------------------------------------------|
    | Kuramoto coupling   | $\sum K_{nm}[1 - \cos(\theta_m - \theta_n)]$                    |
    | Frequency deviation | $\sum (\dot\theta_n - \omega_n)^2$                              |
    | Spectral cost       | Fiedler value penalty (deviation from target connectivity)      |
    | Entropy flux        | Phase distribution entropy                                      |
    | Geometry alignment  | Alignment between weight matrix and target topology             |
    | PGBO coherence      | Phase–geometry bridge operator cost                             |
    | Regularisation      | L2 norm of latent coordinates $\|z\|^2$                         |
    | Stability           | $dV/dt$ sign penalty (penalises increasing Lyapunov functional) |

    Total cost:

    $$U_{\text{total}} = \sum_{k=1}^{8} \lambda_k \cdot C_k$$

    where each $\lambda_k$ is a tunable weight.

## Outer-Cycle Orchestration

The `SSGFEngine` runs a 10-step outer-cycle orchestrator that coordinates the subsystems:

1.  **Phase snapshot** — Record current SCPN state.
2.  **Micro-cycle** — Run fast Kuramoto updates (inner loop).
3.  **Weight decode** — $z \to W$ via the Decoder.
4.  **Laplacian build** — Compute normalised Laplacian.
5.  **Eigensolver** — Jacobi iteration for eigenvalues/eigenvectors.
6.  **Spectral observables** — Extract Fiedler value, spectral gap.
7.  **Cost evaluation** — Compute all 8 cost terms.
8.  **Gradient step** — Update latent coordinates $z$ by gradient descent on $U_{\text{total}}$.
9.  **L16 closure** — Director layer evaluates stability and may apply refusal rules (see [SCPN — Self-Consistent Phenomenological Network](scpn.md)).
10. **Emit snapshot** — Publish updated state for downstream consumers.

## Audio Mapping

The SSGF engine feeds audio synthesis parameters derived from its spectral observables:

- **Carrier frequency modulation** — Scaled from the Fiedler value (higher connectivity → more stable carrier).
- **Spatial positioning** — Derived from the Fiedler eigenvector components (network topology maps to stereo/spatial field).
- **Beat frequency fine-tuning** — Coherence level modulates beat frequency around the SCPN L2 target.

## WebSocket Streaming

Real-time SSGF state streams over `/ws/ssgf`. Each frame contains:

- Current phase vector $\boldsymbol{\theta}$
- Fiedler value and spectral gap
- Cost breakdown
- Coherence score

## Source Files

| Component          | Location                                              |
|--------------------|-------------------------------------------------------|
| SSGF engine (Rust) | `fluctara-rs/crates/fluctara-ssgf/src/`               |
| Decoder            | `fluctara-rs/crates/fluctara-ssgf/src/decoder.rs`     |
| Micro-cycle        | `fluctara-rs/crates/fluctara-ssgf/src/micro_cycle.rs` |
| Spectral bridge    | `fluctara-rs/crates/fluctara-ssgf/src/spectral.rs`    |
| Cost engine        | `fluctara-rs/crates/fluctara-ssgf/src/cost.rs`        |
| SSGF API routes    | `src/fluctara/api/v1/ssgf.py`                         |
| SSGF WebSocket     | `src/fluctara/ws/ssgf.py`                             |
