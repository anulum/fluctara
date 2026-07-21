Consciousness Gates — TCBO & PGBO
===================================

Fluctara implements two topological gating operators used as heuristic
gates on session behaviour. Both live in
``fluctara-rs/crates/fluctara-consciousness/src/``.

.. note::

   The "consciousness" naming reflects design intent, not a validated
   consciousness-detection claim. See the scope note under TCBO below.

TCBO — Topological Consciousness Boundary Observable
------------------------------------------------------

The TCBO computes the H1 persistence of the EEG phase-space embedding —
a measure of topological structure used here as a heuristic gate. When
stable H1 cycles (loops) emerge in the embedded point cloud, the gate
opens.

.. warning::

   **Scope — not validated as a consciousness-state discriminator.** On
   recorded Sleep-EDF EEG at the shipped 2-channel configuration, the
   H1-persistence score saturates and does not separate wake from
   N2/N3/REM (offline validation, 2026-07). The name reflects design
   intent; a state-discrimination claim awaits a validated multi-channel
   study.

Pipeline
^^^^^^^^

1. **Delay embedding** (Takens' theorem):

   Multi-channel EEG signals are embedded into a higher-dimensional
   phase space using time-delay coordinates:

   .. math::

      \mathbf{x}(t) = \bigl[s(t),\; s(t - \tau),\; s(t - 2\tau),\; \ldots,\; s(t - (d-1)\tau)\bigr]

   Default parameters:

   - Embedding dimension :math:`d = 3`
   - Time delay :math:`\tau = 1` sample

2. **Sliding window extraction:**

   A window of embedded points forms the input point cloud for
   topological analysis.

3. **H1 persistence:**

   The engine computes exact Vietoris–Rips persistent homology of the
   embedded window (``vietoris_rips.rs``): H0 bars from Kruskal's
   minimum spanning tree, H1 pairs from the standard column reduction
   of the dimension-2 boundary matrix over :math:`\mathbb{Z}/2` (the
   clearing / twist argument of Chen & Kerber 2011 makes the standalone
   reduction yield the full filtration's pairs). The score is the
   lifetime of the most persistent loop:

   .. math::

      s_{H1} = \max_{(b,d) \,\in\, \mathrm{Dgm}_1} (d - b)

   with :math:`s_{H1} = 0` when no loop exists or none outlives the
   ``persistence_threshold``. A loop-shaped limit cycle scores high; a
   filled noise blob scores near zero. Clouds larger than
   ``subsample_max`` (default 100) are uniformly subsampled first — the
   exact reduction is :math:`O(n^3)` and fills in on loop-dense data.
   (Earlier releases used a radial-spread proxy here; it is gone.)

4. **Logistic gate function:**

   The H1 persistence score is squashed through a logistic sigmoid:

   .. math::

      p_{H1}(t) = \frac{1}{1 + \exp\!\bigl(-\beta \cdot (s_{H1} - s_0)\bigr)}

   Parameters:

   .. list-table::
      :header-rows: 1

      * - Symbol
        - Value
        - Meaning
      * - :math:`\beta`
        - 8.0
        - Steepness of the gate transition
      * - :math:`s_0`
        - 0.0
        - Threshold centre
      * - :math:`\tau_{H1}`
        - 0.72
        - Consciousness gate threshold

5. **Gate decision:**

   .. math::

      \text{gate\_open} = \begin{cases}
        \textbf{true}  & \text{if } p_{H1} > 0.72 \\
        \textbf{false} & \text{otherwise}
      \end{cases}

   When the gate opens, the SCPN system enters a regime where
   higher-order feedback loops (L16 closure, PGBO geometry writes) are
   activated.

PGBO — Phase → Geometry Bridge Operator
-----------------------------------------

The PGBO translates coherent phase dynamics into a symmetric rank-2
tensor field that modulates the propagation geometry of the SSGF
network. It is the mechanism by which sustained neural coherence
physically reshapes the coupling topology.

Equations
^^^^^^^^^

**Covariant phase-flow drive:**

.. math::

   u_\mu = \frac{d\varphi_\mu}{dt} - \alpha \cdot A_\mu

where:

- :math:`\varphi_\mu` is the phase of oscillator :math:`\mu`
- :math:`\alpha` is the covariant coupling constant (default 0.5,
  range 0–5)
- :math:`A_\mu` is a background gauge field (set to zero in the default
  configuration)

**Induced geometry proxy:**

.. math::

   h_{\mu\nu} = \kappa \cdot u_\mu \otimes u_\nu

Properties of :math:`h_{\mu\nu}`:

- Symmetric: :math:`h_{\mu\nu} = h_{\nu\mu}`
- Positive semi-definite: :math:`h_{\mu\nu} v^\mu v^\nu \geq 0`
  for all :math:`v`
- Grows with coherence intensity: :math:`\propto |u|^2`

An optional **traceless projection** isolates shear effects from
volumetric changes:

.. math::

   h^{\text{TL}}_{\mu\nu} = h_{\mu\nu}
     - \frac{1}{N} \text{tr}(h) \cdot \delta_{\mu\nu}

Parameters
^^^^^^^^^^

.. list-table::
   :header-rows: 1

   * - Symbol
     - Range
     - Default
     - Description
   * - :math:`\alpha`
     - 0 – 5.0
     - 0.5
     - Covariant coupling strength
   * - :math:`\kappa`
     - 0 – 5.0
     - 0.3
     - Geometry scaling factor
   * - :math:`u_{\text{cap}}`
     - > 0
     - 10.0
     - Saturation cap on drive magnitude

Physical Interpretation
^^^^^^^^^^^^^^^^^^^^^^^^

When the TCBO gate is open and the PGBO produces a non-trivial
:math:`h_{\mu\nu}`:

1. The coupling topology of the SSGF network is modulated — oscillators
   that are coherently phase-locked strengthen their mutual coupling.
2. This creates a positive feedback loop: coherence → geometry change →
   stronger coupling → deeper coherence.
3. The L16 Director monitors the Lyapunov functional to prevent runaway
   feedback (see :doc:`scpn`).

The PGBO implements, in code, a simplified analogue of how mass-energy
curves spacetime in general relativity — here, phase coherence "curves"
the network geometry.

Interaction Between Gates
--------------------------

The two gates operate in sequence:

1. **TCBO** evaluates whether the EEG signal shows sufficient
   topological complexity (H1 cycles in phase space).
2. If the TCBO gate is open, **PGBO** computes the geometry tensor
   :math:`h_{\mu\nu}` and feeds it into the SSGF engine.
3. The SSGF engine's micro-cycle incorporates the PGBO contribution as
   an additional coupling term.
4. The L16 closure monitors stability and can throttle or refuse
   geometry writes via the PLV gate.

This cascade ensures that geometry modulation only occurs when there is
genuine topological evidence of coherent neural activity, preventing
artefact-driven feedback loops.

Source Files
------------

.. list-table::
   :header-rows: 1

   * - Component
     - Location
   * - TCBO implementation
     - ``fluctara-rs/crates/fluctara-consciousness/src/tcbo.rs``
   * - Vietoris–Rips persistence (H0/H1)
     - ``fluctara-rs/crates/fluctara-consciousness/src/vietoris_rips.rs``
   * - PGBO implementation
     - ``fluctara-rs/crates/fluctara-consciousness/src/pgbo.rs``
   * - Consciousness crate root
     - ``fluctara-rs/crates/fluctara-consciousness/src/lib.rs``
