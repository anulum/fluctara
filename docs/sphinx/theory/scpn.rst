SCPN — Self-Consistent Phenomenological Network
=================================================

The Self-Consistent Phenomenological Network is a 16-layer coupled
oscillator framework that models neural synchronisation dynamics across
biological, cognitive, and environmental timescales. It is the
theoretical core of Fluctara's entrainment engine.

Governing Equation
------------------

Each layer's phase evolves according to the **Unified Phase Dynamics
Equation (UPDE)**, a stochastic Kuramoto-type ODE:

.. math::

   \frac{d\theta_n}{dt} = \Omega_n
     + \sum_{m=1}^{16} K_{nm} \sin(\theta_m - \theta_n)
     + F \cos(\theta_n)
     + \eta_n(t)

where:

.. list-table::
   :widths: 15 85

   * - :math:`\theta_n`
     - Phase of layer *n* (radians).
   * - :math:`\Omega_n`
     - Natural frequency of layer *n* (rad/s). See table below.
   * - :math:`K_{nm}`
     - Inter-layer coupling coefficient (16 × 16 matrix).
   * - :math:`F`
     - External field pressure (default 0.1).
   * - :math:`\eta_n(t)`
     - White noise perturbation (amplitude 0.05 by default).

The solver is an **Euler–Maruyama** stochastic integrator with a default
timestep of :math:`dt = 0.01` s, implemented in
``fluctara-rs/crates/fluctara-physics/src/upde.rs`` with pre-allocated
scratch arrays for zero-allocation execution.

The 16 Layers
-------------

Every layer corresponds to a phenomenological oscillator spanning
biological, cognitive, or environmental processes. Natural frequencies
are sourced from ``src/fluctara/scpn/parameters.py``.

.. list-table::
   :header-rows: 1
   :widths: 5 25 15 15 40

   * - #
     - Name
     - :math:`\Omega_n` (rad/s)
     - Hz (approx.)
     - Domain
   * - L1
     - Quantum Biological
     - 1.329
     - 0.21
     - Sub-cellular quantum coherence effects
   * - L2
     - Neurochemical
     - 251.327
     - 40.0
     - Gamma-band neural oscillation
   * - L3
     - Genomic-Epigenetic
     - 0.628
     - 0.10
     - Gene expression timescales
   * - L4
     - Cellular Synchrony
     - 31.416
     - 5.0
     - Theta-band intercellular coupling
   * - L5
     - Intentional Frame
     - 6.283
     - 1.0
     - Voluntary attention rhythm
   * - L6
     - Gaian Embodiment
     - 49.199
     - 7.83
     - Schumann resonance fundamental
   * - L7
     - Geometrical-Symbolic
     - 3.142
     - 0.50
     - Symbolic/spatial processing
   * - L8
     - Cosmic Information
     - 0.105
     - 0.017
     - Ultra-slow cosmic-scale oscillation
   * - L9
     - Memory Manifold
     - 1.571
     - 0.25
     - Memory consolidation rhythm
   * - L10
     - Identity Manifold
     - 0.942
     - 0.15
     - Self-model update cycle
   * - L11
     - Noospheric-Cultural
     - 0.209
     - 0.033
     - Collective information dynamics
   * - L12
     - Ecological-Gaian
     - 0.042
     - 0.007
     - Ecosystem-scale oscillation
   * - L13
     - Source-Field
     - 0.013
     - 0.002
     - Ultra-low frequency field
   * - L14
     - Transdimensional
     - 0.006
     - 0.001
     - Boundary-condition oscillator
   * - L15
     - Consilium
     - 0.003
     - 0.0005
     - Integrative consilience layer
   * - L16
     - The Director
     - 0.991
     - 0.158
     - Cybernetic closure controller

Coupling Matrix Construction
-----------------------------

The 16 × 16 coupling matrix :math:`K_{nm}` determines inter-layer
interaction strength. It is built in three stages
(``src/fluctara/scpn/parameters.py``):

**Stage 1 — Exponential decay baseline:**

.. math::

   K_{nm}^{(0)} = 0.45 \cdot \exp(-0.3 \cdot |n - m|)

This creates a nearest-neighbour bias: adjacent layers couple strongly,
distant layers weakly.

**Stage 2 — Calibration anchor overrides:**

Specific layer pairs receive empirically calibrated coupling values
that override the baseline:

.. list-table::
   :header-rows: 1

   * - Pair
     - :math:`K_{nm}`
   * - L1 ↔ L2
     - 0.302
   * - L2 ↔ L3
     - 0.201
   * - L3 ↔ L4
     - 0.252
   * - L4 ↔ L5
     - 0.154

**Stage 3 — Cross-hierarchy bridge couplings:**

.. list-table::
   :header-rows: 1

   * - Bridge
     - :math:`K_{nm}`
     - Purpose
   * - L1 ↔ L16
     - 0.05
     - Quantum–Director feedback loop
   * - L5 ↔ L7
     - 0.15
     - Intentional–Symbolic bridge

The matrix is then symmetrised (:math:`K_{nm} = K_{mn}`) and the
diagonal is zeroed (:math:`K_{nn} = 0`).

Kuramoto Order Parameter
-------------------------

The global synchronisation state is measured by the **Kuramoto order
parameter**:

.. math::

   R \, e^{i\Psi} = \frac{1}{N} \sum_{n=1}^{N} e^{i\theta_n}

where :math:`R \in [0, 1]` is the **coherence magnitude**:

- :math:`R \approx 0`: Incoherent — phases are uniformly distributed.
- :math:`R \approx 1`: Fully synchronised — all layers phase-locked.

Fluctara treats :math:`R > 0.95` as **theurgic mode** — the system has
achieved maximal entrainment coherence.

SEC Functional
--------------

The Sustainable Ethical Coherence (SEC) functional is a numerical score of the
model's phases. It does not guarantee stability. It is computed in
``fluctara-rs/crates/fluctara-physics/src/sec_functional.rs``.

.. math::

   V(\boldsymbol{\theta}) = V_{\text{coupling}}
     + V_{\text{frequency}} + V_{\text{entropy}}

**Coupling potential:**

.. math::

   V_{\text{coupling}} = \sum_{n,m} K_{nm} \left[1 - \cos(\theta_n - \theta_m)\right]

**Frequency deviation penalty:**

.. math::

   V_{\text{frequency}} = \lambda_\omega \sum_n \left(\dot{\theta}_n - \omega_n\right)^2

**Phase entropy term:**

.. math::

   V_{\text{entropy}} = \lambda_S \left[\ln B + \sum_{b=1}^{B} p_b \ln p_b\right]

where :math:`p_b` is the share of phases in bin :math:`b` of a histogram with
:math:`B = 16` bins, plus :math:`10^{-12}` so that the logarithm is defined.

Default weights: :math:`\lambda_\omega = 0.1`, :math:`\lambda_S = 0.01`.

The **coherence score** is derived from normalised :math:`V`:

.. math::

   V_{\text{norm}} = \min\left(1, \max\left(0, \frac{V}{V_{\max}}\right)\right), \qquad
   \text{CoherenceScore} = 1 - V_{\text{norm}}

where :math:`V_{\max} = 2 \sum_{n,m} K_{nm}` bounds the coupling term. The other
two terms can exceed it.

What is proved
~~~~~~~~~~~~~~

``formal/lean/CouplingPotential.lean`` contains proofs, checked by Lean in CI,
about the coupling term alone:

- its factored form, which the engine evaluates, equals the sum over pairs;
- it lies between 0 and :math:`V_{\max}` when no coupling is negative, and it is 0
  when all phases are equal;
- with symmetric couplings and **equal** natural frequencies, it never increases
  along the noise-free coupled flow;
- with different natural frequencies it can increase. The proof gives an example
  with two oscillators.

The layers of the catalogue have different natural frequencies and the solver
adds noise, so the third statement does not apply to them. A negative
:math:`dV/dt` describes the last step only; it does not show that the model
converges.

L16 Director Closure
---------------------

Layer 16 (The Director) implements cybernetic closure over the SSGF
engine, defined in
``fluctara-rs/crates/fluctara-physics/src/l16_closure.rs``.

**PI controllers** with anti-windup regulate three cost-term weights
(:math:`\lambda_7, \lambda_8, \lambda_{10}`):

.. math::

   u(t) = K_p \cdot e(t) + K_i \int_0^t e(\tau)\,d\tau

Integral is clamped to :math:`[-10, +10]`; output bounded to
:math:`[0.01, 10.0]`.

**H_rec Lyapunov candidate** monitors attractor alignment + predictive
error + entropy flux. If :math:`H_{\text{rec}}` rises for :math:`K`
consecutive steps, the Director applies **refusal rules**:

1. Learning rate :math:`\text{lr}_z \leftarrow 0.5 \cdot \text{lr}_z`
2. Step size :math:`D_\theta \leftarrow 0.8 \cdot D_\theta`
3. Delay :math:`\tau_d \leftarrow 1.2 \cdot \tau_d`

A **PLV (Phase Locking Value) gate** prevents L7/L9 writes unless
sustained PLV exceeds the configured threshold (default window: 60–120
samples).

SCPN → Audio Mapping
---------------------

The ``SCPNBridge`` (in ``src/fluctara/scpn/``) translates SCPN state
into audio synthesis parameters:

.. list-table::
   :header-rows: 1

   * - Audio parameter
     - SCPN source
     - Formula
   * - Beat frequency
     - L2 phase velocity
     - :math:`\text{beat\_hz} = \text{clamp}(|\dot{\theta}_2| \times 10,\; 0.5,\; 40.0)`
   * - Brainwave band
     - Derived from beat_hz
     - delta < 4, theta 4–8, alpha 8–13, beta 13–30, gamma > 30
   * - Spatial angle
     - L7 phase
     - :math:`(\theta_7 \times 57.2958) \bmod 360°`
   * - Theurgic mode
     - Global :math:`R`
     - Activated when :math:`R > 0.95`

Compiled Conduction-Delayed Kuramoto-Sakaguchi-PRC (``CompiledKuramotoV1``)
---------------------------------------------------------------------------

Alongside the unforced 16-layer UPDE, Fluctara provides a data-compiled
oscillator solver (``fluctara-rs/crates/fluctara-physics/src/compiled_kuramoto.rs``,
``src/fluctara/scpn/kuramoto_compiler.py``) exposed via account-isolated
``POST /api/v1/scpn/compile``, ``/ws/scpn`` (``"action": "compile"``), PyO3
``RustCompiledKuramoto``, and WebAssembly ``WasmCompiledKuramoto``:

.. math::

   \mathrm{d}\theta_i = \Biggl[\omega_i
     + \sum_{e \in \mathcal{E}_i} K_e \sin\bigl(\theta_{j(e)}(t - \tau_e) - \theta_i(t) - \alpha_e^0\bigr)
     + \sum_{m=1}^{M} 2\,u_m(t)\,g_{im}\,\mathcal{Z}_i(\theta_i)\,\cos\bigl(\psi_m(t) - \phi_{im}\bigr)
     + \sum_{k=1}^{K_{\text{obs}}} H_{ik}\,q_k(t)\,\sin\bigl(\hat{\theta}_k(t) + \omega_k \hat{\tau}_{\text{lat},k} - \theta_i(t)\bigr)\Biggr]\mathrm{d}t
     + \sigma_i\,\mathrm{d}W_i

- **Winfree infinitesimal PRCs:** Supports monophasic Type-I SNIC sensitivity
  :math:`\mathcal{Z}_{\text{I}}(\theta_i) = 1 - \cos\theta_i \ge 0` (Ermentrout,
  *Neural Comput.* 8:979–1001, 1996) and biphasic Type-II resonator sensitivity
  :math:`\mathcal{Z}_{\text{II}}(\theta_i) = -\sin\theta_i \in [-1, 1]`
  (Hansel, Mato & Meunier, *Neural Comput.* 7:307–337, 1995).
- **Circular delay ring & linear interpolation bound:** Fractional-step delays
  linearly interpolate adjacent unit-circle :math:`(\sin\theta_j, \cos\theta_j)`
  samples without per-edge ``hypot`` renormalisation, introducing a bounded chord
  shrinkage of at most :math:`1 - \cos(\omega_j \Delta t / 2)` (about ``0.79 %``
  at ``40 Hz`` and :math:`\Delta t = 1\text{ ms}`).
- **Calibration honesty:** Typed request numbers act strictly as user-entered
  anchors (``calibrated: false``); ``calibrated: true`` requires a server-owned
  ``CalibrationPassport`` (``passport_sha256``) carrying both ``measured_eeg``
  IAF and ``measured_hrv_sweep`` breathing resonance record identifiers.
  Both ``PUR-PERSONALISE`` and ``PUR-BIOMETRIC`` must permit their use.

Source Files
------------

.. list-table::
   :header-rows: 1

   * - Component
     - Location
   * - UPDE integrator
     - ``fluctara-rs/crates/fluctara-physics/src/upde.rs``
   * - Compiled Kuramoto-PRC
     - ``fluctara-rs/crates/fluctara-physics/src/compiled_kuramoto.rs``
   * - Kuramoto protocol compiler
     - ``src/fluctara/scpn/kuramoto_compiler.py``
   * - Kuramoto reference solver
     - ``src/fluctara/scpn/kuramoto_reference.py``
   * - Connectome structural prior
     - ``src/fluctara/scpn/data/neuro_autonomic_connectome_prior_v1.json``
   * - Layer parameters
     - ``src/fluctara/scpn/parameters.py``
   * - Coupling matrix
     - ``src/fluctara/scpn/parameters.py``
   * - SEC functional
     - ``fluctara-rs/crates/fluctara-physics/src/sec_functional.rs``
   * - L16 closure
     - ``fluctara-rs/crates/fluctara-physics/src/l16_closure.rs``
   * - SCPN bridge (Python)
     - ``src/fluctara/scpn/``
   * - SCPN knowledge layer
     - ``src/fluctara/scpn/knowledge.py``
