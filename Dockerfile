# Stage 1: the pinned Rust toolchain. The wheel builder below copies it, so the
# extension compiles against the same CPython as the runtime.
FROM rust:1.98.1-slim AS rust-toolchain

# Stage 2: build the native engine wheel for CPython 3.12 from the locked crate graph.
FROM python:3.12.14-slim AS wheel-builder

# The C and C++ toolchain (ONNX Runtime links the C++ standard library) and the
# OpenSSL headers for the crates that link it.
RUN apt-get update \
    && apt-get install -y --no-install-recommends gcc g++ libc6-dev libssl-dev pkg-config \
    && rm -rf /var/lib/apt/lists/*

COPY --from=rust-toolchain /usr/local/rustup /usr/local/rustup
COPY --from=rust-toolchain /usr/local/cargo /usr/local/cargo
ENV RUSTUP_HOME=/usr/local/rustup \
    CARGO_HOME=/usr/local/cargo \
    PATH=/usr/local/cargo/bin:$PATH

WORKDIR /build
COPY fluctara-rs/ fluctara-rs/

RUN pip install --no-cache-dir maturin==1.15.0 \
    && maturin build --release --locked \
        --manifest-path fluctara-rs/crates/fluctara-python/Cargo.toml \
        --interpreter python3.12 --out /wheels

# Stage 3: the runtime. Install the application in editable mode with the
# dependencies pinned and hash-checked by the lock the runtime SBOM describes.
FROM python:3.12.14-slim

# FFmpeg encodes Studio audio and video exports.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd -r fluctara && useradd -r -g fluctara fluctara

WORKDIR /app

COPY docs/trust/sbom/requirements-runtime-py3.12.txt /tmp/requirements-runtime.txt
RUN pip install --no-cache-dir --require-hashes -r /tmp/requirements-runtime.txt \
    && rm /tmp/requirements-runtime.txt

COPY alembic.ini LICENSE README.md pyproject.toml ./
COPY src/ ./src/
COPY privacy/profile_field_taxonomy_v1.json ./privacy/
COPY deploy/container-start.sh ./deploy/
# Checkout permissions can be owner-only. Make the copied tree readable to the
# service user while keeping writes restricted to its owner (root).
RUN chmod -R a+rX,go-w /app \
    && pip install --no-cache-dir --no-deps -e .

COPY --from=wheel-builder /wheels/ /tmp/wheels/
RUN pip install --no-cache-dir --no-deps /tmp/wheels/*.whl \
    && rm -rf /tmp/wheels \
    && python -c "import fluctara_engine"

RUN mkdir -p /data && chown fluctara:fluctara /data

EXPOSE 8000

# Every store lives in the data volume under the names production uses
# (deploy/setup.sh); mail stays in the local sink until an operator configures it.
ENV FLUCTARA_PRODUCTION=true \
    FLUCTARA_DB_PATH=/data/app.db \
    FLUCTARA_DB_URL=sqlite:////data/app.db \
    FLUCTARA_AUTH_DB_PATH=/data/auth.db \
    FLUCTARA_BILLING_DB_PATH=/data/billing.db \
    FLUCTARA_MAIL_DB_PATH=/data/mail.db \
    FLUCTARA_RIGHTS_DB_PATH=/data/rights.db \
    FLUCTARA_DELIVERY_DB_PATH=/data/delivery.db \
    FLUCTARA_EVIDENCE_GRAPH_DB_PATH=/data/evidence-graph.db \
    FLUCTARA_CLAIM_LIFECYCLE_DB_PATH=/data/claim-lifecycle.db \
    FLUCTARA_MAIL_TRANSPORT=sink \
    FLUCTARA_MAIL_ALLOW_REAL_SEND=false \
    FLUCTARA_IMAP_ALLOW_REAL_POLL=false \
    FLUCTARA_HOST=0.0.0.0 \
    FLUCTARA_LOG_LEVEL=INFO

VOLUME ["/data"]

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')" || exit 1

USER fluctara

CMD ["sh", "/app/deploy/container-start.sh"]
