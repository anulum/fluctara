# Installation

Fluctara requires Python 3.14+ and optionally a Rust toolchain for the native computation extension.

## Supported platforms

| System | Processor | CPython |
|--------|-----------|---------|
| Linux with glibc 2.39 or newer | x86-64 | 3.14, 3.14 free-threaded, 3.15 |
| Linux with glibc 2.39 or newer | ARM64 | 3.14, 3.14 free-threaded, 3.15 |

The release build makes a wheel of the native extension for each of these
combinations, installs it and tests it. No other system is tested, macOS and
Windows included. There the Python package may work, and the native extension has
to be built from source.

## Minimal Install (Python Only)

``` bash
# Clone the repository
git clone https://github.com/anulum/fluctara.git
cd fluctara

# Create virtual environment
python -m venv .venv
source .venv/bin/activate    # Linux/macOS
.venv\Scripts\activate       # Windows

# Install core dependencies
pip install -e .
```

The minimal install supports the embedded Python SDK and command-line version check. Audio synthesis uses pure NumPy fallbacks when the Rust extension is absent. Install the full extra before starting the API server.

## Full Install (All Features)

``` bash
pip install -e ".[all]"
```

The `all` extra installs:

| Package      | Purpose                                              |
|--------------|------------------------------------------------------|
| `scipy`      | Advanced signal processing (Welch's method, filters) |
| `soundfile`  | WAV file I/O                                         |
| `sqlalchemy` | ORM and database persistence                         |
| `alembic`    | Database schema migrations                           |
| `httpx`      | Async HTTP client (device integrations)              |
| `websockets` | WebSocket client library                             |
| `bleak`      | Bluetooth Low Energy (BLE device communication)      |
| `brainflow`  | EEG device adapters (Muse, OpenBCI, etc.)            |

## Development Install

``` bash
pip install -e ".[dev]"
```

Adds: `pytest`, `pytest-asyncio`, `pytest-cov`, `pytest-benchmark`, `ruff`, `mypy`, `httpx`.

## Rust Extension (Optional)

The Rust extension provides hardware-optimised audio synthesis, SCPN physics, and signal processing. It requires:

- [Rust toolchain](https://rustup.rs/) (stable)
- [maturin](https://www.maturin.rs/)

``` bash
pip install maturin
cd fluctara-rs
maturin develop          # Debug build (fast compile)
maturin develop --release  # Release build (LTO, optimised)
```

The extension is imported automatically when available; the system degrades gracefully to NumPy-based fallbacks when it is not.

### Optional ONNX Models and CPU Requirements

Server-configured ONNX models (`FLUCTARA_GENERATIVE_MODEL_PATH` and `FLUCTARA_ARCANE_MODEL`) require a matching 64-character SHA-256 hex digest in `FLUCTARA_GENERATIVE_MODEL_SHA256` or `FLUCTARA_ARCANE_MODEL_SHA256`. Every model file is verified in memory before ONNX Runtime builds a single-threaded session; missing or mismatched digests fail closed without loading weights. On x86-64 hosts without AVX2 instructions, ONNX Runtime stays unavailable and both endpoints keep their documented unavailable or template fallback behaviour.

## Installing from release wheels

The `fluctara` application wheel provides the Python SDK and CLI. The
`fluctara-python` wheel provides the compiled `fluctara_engine` module.

For the native extension, choose the wheel that matches your processor and
CPython ABI among the [supported platforms](#supported-platforms).

## Verify the API server

``` bash
# Check version
fluctara --version

# Install the API server dependencies
pip install -e ".[all]"

# Start the API server
fluctara serve
```

Open `http://localhost:8000/live` to verify that the process responds. Then
open `http://localhost:8000/ready`. It returns HTTP 200 with `"status": "ok"`
when the database, the background worker and any configured Redis backplane
are ready.
