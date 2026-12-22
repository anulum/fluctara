.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Sphinx Documentation Index

Fluctara Documentation
======================

.. toctree::
   :maxdepth: 1
   :caption: Geometry workbench

   userguide/ssgf-workspace

**Rust-first SCPN audio engine with biometric feedback and per-session verification.**

Fluctara computes personalised binaural and isochronic audio protocols from a
16-layer coupled oscillator model (SCPN), measures the response with the EVS
engine, and closes the loop with real-time biometric feedback. The compute core
is Rust; the API layer is Python/FastAPI. New here? Start with
:doc:`getting-started/overview`.

.. list-table:: At a Glance
   :widths: 30 70

   * - **Status**
     - Active development, v\ |metric:version| (public API may still change)
   * - **License**
     - AGPL-3.0-or-later (commercial licensing available)
   * - **Python**
     - >= 3.14
   * - **Rust**
     - 2024 edition, |metric:rust_crates| crates, |metric:rust_modules| modules,
       |metric:rust_tests| tests
   * - **API routers**
     - |metric:rest_routers| REST (|metric:rest_operations| operations) +
       |metric:ws_routers| WebSocket (|metric:ws_endpoints| endpoints)
   * - **Engines**
     - |metric:python_packages| Python packages, |metric:persistent_stores|
       ORM-backed persistent stores
   * - **Devices**
     - |metric:device_types| catalogued device types
       (|metric:device_adapters_unqualified| with an unqualified local adapter;
       none hardware-qualified yet)
   * - **Tests**
     - |metric:total_tests| (|metric:python_tests| Python +
       |metric:rust_tests| Rust), |metric:coverage_floor| coverage gate

.. toctree::
   :maxdepth: 2
   :caption: Getting Started

   getting-started/overview
   getting-started/installation
   getting-started/quickstart
   getting-started/first-session

.. toctree::
   :maxdepth: 2
   :caption: Theory & Science

   theory/scpn
   theory/clinical-protocols
   theory/evs
   theory/ssgf
   theory/consciousness-gates
   theory/audio-synthesis
   theory/lif
   theory/feature-reference

.. toctree::
   :maxdepth: 2
   :caption: Architecture

   architecture/overview
   architecture/rust-crates
   architecture/audio-contracts
   architecture/entrainment-contracts
   architecture/ssgf-contracts
   architecture/signal-contracts
   architecture/physics-contracts
   architecture/python-packages
   architecture/database
   architecture/middleware
   architecture/lazy-registry
   architecture/api-surface-ledger
   architecture/native-documentation
   architecture/type-contracts

.. toctree::
   :maxdepth: 2
   :caption: API Reference

   api/authentication
   api/audio
   api/studio-projects
   api/studio-exports
   api/biometrics
   api/wellness-tracker
   api/audio-schedule
   api/clinical
   api/protocols
   api/entrainment
   api/closedloop
   api/evs
   api/scpn
   api/devices
   api/capabilities
   api/active_sensing
   api/device_conformance
   api/device_bench
   api/acquisition
   api/optical
   api/closed-loop-shadow
   api/embed
   api/edge_runtime
   api/edge_sync
   api/qualification
   api/measure_qualification
   api/timing_qualification
   api/outcome_registry
   api/self_tracking_studies
   api/causal_adaptation
   api/programmes
   api/catalogue
   api/commerce
   api/commerce-checkout
   api/commerce-delivery
   api/protocol_packages
   api/sessions
   api/analytics
   api/progress
   api/intelligence
   api/sleep
   api/community
   api/gamification
   api/marketplace
   api/enterprise
   api/research
   api/privacy
   api/body-profiles
   api/calibration-passport
   api/context-profiles
   api/profile-io
   api/personal-constraint-compiler
   api/accessibility-substitution-atlas
   api/user-sovereignty
   api/delivery
   api/session-history
   api/evidence_graph
   api/evidence_findings
   api/claim-lifecycle
   api/mail
   api/billing
   api/spaceweather
   api/cosmic-ephemeris
   api/cosmic-sonification
   api/cosmic-lab
   api/learn
   api/sdk
   api/integration-contracts
   api/i18n
   api/cymatics
   api/lif
   api/websockets
   api/remaining-endpoints
   api/discovery
   api/public-statistics

.. toctree::
   :maxdepth: 2
   :caption: User Guide

   userguide/cli
   userguide/configuration
   userguide/studio
   userguide/neuron-model
   userguide/sleep-journal
   userguide/progress
   userguide/evidence_findings
   userguide/devices
   userguide/protocols

.. toctree::
   :maxdepth: 2
   :caption: Operations

   operations/commerce-fulfilment
   operations/commerce-delivery
   operations/public-storefront
   operations/evidence-store-migration
   operations/observability-reconciliation
   operations/service-level-objectives
   operations/public-reliability-ledger
   operations/disaster-recovery
   operations/audio-render-capacity
   operations/audio-routing-calibration

.. toctree::
   :maxdepth: 2
   :caption: Tutorials

   tutorials/binaural-session
   tutorials/closed-loop
   tutorials/clinical-protocol
   tutorials/scpn-exploration

.. toctree::
   :maxdepth: 2
   :caption: Performance

   benchmarks/coverage
   benchmarks/startup
   benchmarks/audio-generation
   benchmarks/cosmic-backends
   benchmarks/protocol-engine
   benchmarks/consciousness-gate
   benchmarks/closed-loop
   benchmarks/contract-types
   benchmarks/load-baseline

Indices and tables
==================

* :ref:`genindex`
* :ref:`modindex`
* :ref:`search`

.. |metric:version| replace:: 0.4.0
.. |metric:rust_crates| replace:: 20
.. |metric:rust_modules| replace:: 230+
.. |metric:rust_tests| replace:: 1,100+
.. |metric:rest_routers| replace:: 200+
.. |metric:rest_operations| replace:: 2,300+
.. |metric:ws_routers| replace:: 14
.. |metric:ws_endpoints| replace:: 24
.. |metric:python_packages| replace:: 120+
.. |metric:persistent_stores| replace:: 67
.. |metric:device_types| replace:: 39
.. |metric:device_adapters_unqualified| replace:: 17
.. |metric:total_tests| replace:: 19,000+
.. |metric:python_tests| replace:: 17,000+
.. |metric:coverage_floor| replace:: 100.00 %
