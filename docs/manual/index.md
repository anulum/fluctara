# Fluctara Documentation

**Rust-first SCPN audio engine with biometric feedback and per-session verification.**

Fluctara computes personalised binaural and isochronic audio protocols from a 16-layer coupled oscillator model (SCPN), measures the response with the EVS engine, and closes the loop with real-time biometric feedback. The compute core is Rust; the API layer is Python/FastAPI. New here? Start with [Overview — What Fluctara Is and Who It's For](getting-started/overview.md).

**At a Glance**

|                     |                                                           |
|---------------------|-----------------------------------------------------------|
| **Status**          | Active development, v0.2.0 (public API may still change)  |
| **License**         | AGPL-3.0-or-later (commercial licensing available)        |
| **Python**          | \>= 3.11                                                  |
| **Rust**            | 2024 edition, 16 crates, 190 modules, 693 tests           |
| **API routers**     | 198 REST (2,260 operations) + 15 WebSocket (25 endpoints) |
| **Engines**         | 93 domain packages, 57 ORM-backed persistent stores       |
| **Device adapters** | 30 (EEG, HRV, fNIRS, CGM, wearables)                      |
| **Tests**           | 11,975 (11,282 Python + 693 Rust), 96.68 % coverage gate  |
