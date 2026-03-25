Installation
============

Fluctara requires Python 3.11+ and optionally a Rust toolchain for the
native computation extension.

Minimal Install (Python Only)
------------------------------

.. code-block:: bash

   # Clone the repository
   git clone https://github.com/anulum/fluctara.git
   cd fluctara

   # Create virtual environment
   python -m venv .venv
   source .venv/bin/activate    # Linux/macOS
   .venv\Scripts\activate       # Windows

   # Install core dependencies
   pip install -e .

This installs the minimal dependency set: ``fastapi``, ``uvicorn``,
``pydantic``, and ``numpy``. Audio synthesis uses pure NumPy fallbacks
(slower but functional).

Full Install (All Features)
----------------------------

.. code-block:: bash

   pip install -e ".[all]"

The ``all`` extra installs:

.. list-table::
   :header-rows: 1
   :widths: 30 70

   * - Package
     - Purpose
   * - ``scipy``
     - Advanced signal processing (Welch's method, filters)
   * - ``soundfile``
     - WAV file I/O
   * - ``sqlalchemy``
     - ORM and database persistence
   * - ``alembic``
     - Database schema migrations
   * - ``httpx``
     - Async HTTP client (device integrations)
   * - ``websockets``
     - WebSocket client library
   * - ``bleak``
     - Bluetooth Low Energy (BLE device communication)
   * - ``brainflow``
     - EEG device adapters (Muse, OpenBCI, etc.)

Development Install
--------------------

.. code-block:: bash

   pip install -e ".[dev]"

Adds: ``pytest``, ``pytest-asyncio``, ``pytest-cov``, ``pytest-benchmark``,
``ruff``, ``mypy``, ``httpx``.

Rust Extension (Optional)
--------------------------

The Rust extension provides hardware-optimised audio synthesis, SCPN
physics, and signal processing. It requires:

- `Rust toolchain <https://rustup.rs/>`_ (stable)
- `maturin <https://www.maturin.rs/>`_

.. code-block:: bash

   pip install maturin
   cd fluctara-rs
   maturin develop          # Debug build (fast compile)
   maturin develop --release  # Release build (LTO, optimised)

The extension is imported automatically when available; the system
degrades gracefully to NumPy-based fallbacks when it is not.

Verify Installation
--------------------

.. code-block:: bash

   # Check version
   fluctara --version

   # Run the test suite
   python -m pytest tests/ -q

   # Start the API server
   fluctara serve

Navigate to ``http://localhost:8000/health`` to verify the server is
running. The response should include:

.. code-block:: json

   {
     "api": "ok",
     "version": "0.1.0",
     "status": "ok"
   }
