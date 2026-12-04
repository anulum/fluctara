# Fluctara Documentation

**Rust-first SCPN audio engine with biometric feedback and per-session verification.**

Fluctara computes personalised binaural and isochronic audio protocols from a 16-layer coupled oscillator model (SCPN), measures the response with the EVS engine, and closes the loop with real-time biometric feedback. The compute core is Rust; the API layer is Python/FastAPI. New here? Start with [Overview — What Fluctara Is and Who It's For](getting-started/overview.md).

**At a Glance**

|                     |                                                           |
|---------------------|-----------------------------------------------------------|
| **Status**          | Active development, v<!-- metric:version -->0.3.0<!-- /metric --> (public API may still change) |
| **License**         | AGPL-3.0-or-later (commercial licensing available)        |
| **Python**          | \>= 3.11                                                  |
| **Rust**            | 2024 edition, <!-- metric:rust_crates -->20<!-- /metric --> crates, <!-- metric:rust_modules -->190+<!-- /metric --> modules, <!-- metric:rust_tests -->1,000+<!-- /metric --> tests |
| **API routers**     | <!-- metric:rest_routers -->200+<!-- /metric --> REST (<!-- metric:rest_operations -->2,300+<!-- /metric --> operations) + <!-- metric:ws_routers -->14<!-- /metric --> WebSocket (<!-- metric:ws_endpoints -->24<!-- /metric --> endpoints) |
| **Engines**         | <!-- metric:python_packages -->110+<!-- /metric --> Python packages, <!-- metric:persistent_stores -->66<!-- /metric --> ORM-backed persistent stores |
| **Devices**         | <!-- metric:device_types -->33<!-- /metric --> catalogued device types (<!-- metric:device_adapters_unqualified -->10<!-- /metric --> with an unqualified local adapter; none hardware-qualified yet) |
| **Tests**           | <!-- metric:total_tests -->17,000+<!-- /metric --> (<!-- metric:python_tests -->16,000+<!-- /metric --> Python + <!-- metric:rust_tests -->1,000+<!-- /metric --> Rust), <!-- metric:coverage_floor -->99.29 %<!-- /metric --> coverage gate |
