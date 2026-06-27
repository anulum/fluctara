Fluctara Documentation
======================

**Consciousness-grade audio entrainment engine with SCPN physics.**

Fluctara generates personalized binaural and isochronic audio protocols
driven by a 16-layer coupled oscillator model (SCPN), real-time biometric
feedback, and clinically referenced protocols. The compute core is Rust;
the API layer is Python/FastAPI.

.. list-table:: At a Glance
   :widths: 30 70

   * - **Status**
     - Pre-Alpha v0.1.0
   * - **License**
     - AGPL-3.0-or-later (commercial licensing available)
   * - **Python**
     - >= 3.11
   * - **Rust**
     - 2024 edition, 16 crates
   * - **API routers**
     - 74 REST + 14 WebSocket
   * - **Engines**
     - 68 domain packages, ORM-backed persistent engines
   * - **Device adapters**
     - 30+ (EEG, HRV, fNIRS, CGM, wearables)

.. toctree::
   :maxdepth: 2
   :caption: Getting Started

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
   theory/unprecedented-features

.. toctree::
   :maxdepth: 2
   :caption: Architecture

   architecture/overview
   architecture/rust-crates
   architecture/python-packages
   architecture/database
   architecture/middleware
   architecture/lazy-registry

.. toctree::
   :maxdepth: 2
   :caption: API Reference

   api/authentication
   api/audio
   api/biometrics
   api/clinical
   api/protocols
   api/entrainment
   api/closedloop
   api/evs
   api/scpn
   api/devices
   api/sessions
   api/analytics
   api/intelligence
   api/sleep
   api/community
   api/gamification
   api/marketplace
   api/enterprise
   api/research
   api/privacy
   api/mail
   api/billing
   api/spaceweather
   api/sdk
   api/i18n
   api/websockets
   api/remaining-endpoints
   api/discovery

.. toctree::
   :maxdepth: 2
   :caption: User Guide

   userguide/cli
   userguide/configuration
   userguide/devices
   userguide/protocols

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

   benchmarks/startup
   benchmarks/audio-generation

Indices and tables
==================

* :ref:`genindex`
* :ref:`modindex`
* :ref:`search`
