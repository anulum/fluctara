# The digests name the exact base images; Dependabot proposes newer ones.
# Stage 1: the pinned Rust toolchain. The wheel builder below copies it, so the
# extension compiles against the same CPython as the runtime.
FROM rust:1.100.1-slim@sha256:bdf548b9314415469f081d13981d641e7720fb716ca288af2006993cdf8fd819 AS rust-toolchain

# Stage 2: build the native engine wheel for CPython 3.14 from the locked crate graph.
FROM python:3.14.10-slim@sha256:f57c4c23b985d95deea5bc5249e2f9c8a512b4cc9d5d3fd31900cbd2f5f0a604 AS wheel-builder

# The C and C++ toolchain (ONNX Runtime links the C++ standard library) and the
# OpenSSL headers for the crates that link it. Debian 13 (trixie) versions are pinned,
# so a rebuild installs the same packages. A Debian point release removes superseded
# versions from the archive; refresh the pins with `apt-cache policy <package>` in the
# base image then.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        gcc=4:14.2.0-1 \
        g++=4:14.2.0-1 \
        libc6-dev=2.41-12+deb13u6 \
        libssl-dev=3.5.10-1~deb13u1 \
        pkg-config=1.8.1-4 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=rust-toolchain /usr/local/rustup /usr/local/rustup
COPY --from=rust-toolchain /usr/local/cargo /usr/local/cargo
ENV RUSTUP_HOME=/usr/local/rustup \
    CARGO_HOME=/usr/local/cargo \
    PATH=/usr/local/cargo/bin:$PATH

WORKDIR /build
COPY fluctara-rs/ fluctara-rs/
COPY requirements/ci/requirements-ci-python-matrix-builder.txt /tmp/requirements-builder.txt

RUN pip install --no-cache-dir --require-hashes -r /tmp/requirements-builder.txt \
    && maturin build --release --locked \
        --manifest-path fluctara-rs/crates/fluctara-python/Cargo.toml \
        --interpreter python3.14 --out /wheels

# Stage 3: the runtime. Install the application in editable mode with the
# dependencies pinned and hash-checked by the lock the runtime SBOM describes.
FROM python:3.14.10-slim@sha256:f57c4c23b985d95deea5bc5249e2f9c8a512b4cc9d5d3fd31900cbd2f5f0a604

# FFmpeg encodes Studio audio and video exports. Pinned like the builder's packages.
# The base image lags Debian's security archive: the C library, OpenSSL, Zstandard and
# shadow-utils (login.defs, passwd) are raised to the fixed revisions the image scan requires.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg=7:7.1.6-0+deb13u1 \
        libc6=2.41-12+deb13u6 \
        libc-bin=2.41-12+deb13u6 \
        libssl3t64=3.5.10-1~deb13u1 \
        openssl=3.5.10-1~deb13u1 \
        openssl-provider-legacy=3.5.10-1~deb13u1 \
        libzstd1=1.5.7+dfsg-1+deb13u1 \
        login.defs=1:4.17.5-0+deb13u1 \
        passwd=1:4.17.5-0+deb13u1 \
    && rm -rf /var/lib/apt/lists/*

# A fixed numeric identity, so USER resolves without the image's passwd file. 999:999
# is what `useradd -r` assigned in earlier images, so an existing /data volume keeps
# its owner.
RUN groupadd -r -g 999 fluctara && useradd -r -u 999 -g fluctara fluctara

WORKDIR /app

COPY docs/trust/sbom/requirements-runtime-py3.14.txt /tmp/requirements-runtime.txt
RUN pip install --no-cache-dir --require-hashes -r /tmp/requirements-runtime.txt \
    && rm /tmp/requirements-runtime.txt

COPY alembic.ini LICENSE README.md pyproject.toml ./
COPY src/ ./src/
COPY docs/site/js/sensory-*-data.js ./docs/site/js/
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

# The service installs nothing at run time. Removing pip after the last install keeps
# its vendored copies of msgpack, urllib3 and pkg_resources out of the shipped image.
RUN python -m pip uninstall --yes pip \
    && ! python -c "import pip"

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

# Exec form: an unready service raises in urlopen, so python exits 1 (unhealthy).
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8000/ready')"]

USER 999:999

CMD ["sh", "/app/deploy/container-start.sh"]
