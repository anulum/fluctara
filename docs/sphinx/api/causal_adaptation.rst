.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Causal Adaptation and Randomisation Documentation

Causal Adaptation and Randomisation
====================================

The causal package provides a deterministic, offline core for prespecified
micro-randomised comparisons. It records known assignment probabilities,
applies safety and feasibility vetoes before adaptation, and estimates a
constant marginal proximal excursion effect with weighted and centred least
squares (WCLS) and Newey--West uncertainty.

Scientific and Authority Boundary
---------------------------------

This package does not field an experiment. It has no HTTP router, scheduler,
database, programme executor, or live-study authority. A
``CausalProtocol`` must name the externally approved authority, protocol,
compiler, safety, outcome-registry, and source-programme revisions. The core
can produce deterministic assignment proposals and calibration evidence only;
an authorised caller remains responsible for consent, governance, monitoring,
delivery, and persistence.

``PredictionSummary`` and ``AssociationSummary`` have separate schemas and
claim boundaries; neither can carry a causal result kind. ``EffectEstimate``
accepts only an estimated causal excursion effect or an explicit unavailable
state. Unscheduled analysis looks return unavailable rather than a causal
label. A causal result is also unavailable whenever integrity, positivity,
timing, missingness, or frozen-look requirements fail. Simulation evidence
cannot authorise clinical use or live fielding.

Assignment and Adaptation
-------------------------

At each eligible decision, the intervention probability is

.. math::

   p_t = \operatorname{clip}\{p_0 + \lambda\tanh(x_t^T\theta_t),
   p_{\min}, p_{\max}\}.

The baseline probability, exploration bounds, feature order, adaptation
strength, coefficient limits, decision schedule, washout, burden, and stop
rules are immutable protocol content. Safety, compiler, availability, washout,
and burden decisions dominate the adaptive score. ``no_action`` remains the
fail-closed outcome.

Assignments use a counter-based SHA-256 draw derived from the protocol seed,
owner-scoped participant pseudonym, decision index, history digest, and policy
state digest. The receipt stores the exact probability and draw so later
analysis does not reconstruct a propensity from mutable state.

Estimation and Sensitivity
--------------------------

The version-one estimator uses stabilised WCLS weights and a frozen centring
probability. Newey--West heteroskedasticity-and-autocorrelation-consistent
uncertainty is evaluated only at prespecified looks, with a finite Bonferroni
allocation. Diagnostics expose the observed propensity range and maximum
weight.

The primary analysis uses complete proximal outcomes and states that
identifying assumption explicitly. Missingness is stratified by action and
time. Worst-case bounded-outcome sensitivity withdraws the causal conclusion
when any permitted completion changes its sign or decision. The package does
not silently impute outcomes or fit an unreviewed response model.

Numerical Backends
------------------

The bounded-probability, deterministic-draw, and WCLS kernels have equivalent
Python-reference and Rust/PyO3 implementations. The compiled backend is chosen
automatically when installed. Set
``FLUCTARA_CAUSAL_KERNEL_BACKEND=python`` before process start to force the
reference path for audit or reproduction. Public kernel calls may also select
``python`` or ``rust`` explicitly; requesting an unavailable Rust backend fails
closed.

Primary Method References
-------------------------

* `Klasnja et al., micro-randomised trial design <https://pmc.ncbi.nlm.nih.gov/articles/PMC4732571/>`_
* `Boruvka et al., WCLS causal effect moderation <https://pmc.ncbi.nlm.nih.gov/articles/PMC9276848/>`_
* `Qian et al., missing data in micro-randomised trials <https://pmc.ncbi.nlm.nih.gov/articles/PMC12618347/>`_

Python API
----------

.. automodule:: fluctara.causal
   :members:

.. automodule:: fluctara.causal.assignment
   :members:

.. automodule:: fluctara.causal.adaptation
   :members:

.. automodule:: fluctara.causal.estimation
   :members:

.. automodule:: fluctara.causal.sensitivity
   :members:

.. automodule:: fluctara.causal.calibration
   :members:

.. automodule:: fluctara.causal.integrity
   :members:

.. automodule:: fluctara.causal.native
   :members:
