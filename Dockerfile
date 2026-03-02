# Stage 1: Build Rust extension
FROM rust:1.84-slim AS rust-builder

RUN apt-get update && apt-get install -y python3-dev python3-venv && rm -rf /var/lib/apt/lists/*

WORKDIR /build
COPY fluctara-rs/ fluctara-rs/

RUN python3 -m venv /opt/venv && \
    /opt/venv/bin/pip install maturin && \
    cd fluctara-rs && \
    /opt/venv/bin/maturin build --release -o /wheels

# Stage 2: Python runtime
FROM python:3.12-slim

WORKDIR /app

COPY pyproject.toml .
COPY src/ src/

RUN pip install --no-cache-dir -e ".[all]"

COPY --from=rust-builder /wheels/*.whl /tmp/
RUN pip install --no-cache-dir /tmp/*.whl 2>/dev/null || true && rm -rf /tmp/*.whl

EXPOSE 8000

ENV FLUCTARA_DB_PATH=/data/fluctara.db
ENV FLUCTARA_HOST=0.0.0.0

VOLUME ["/data"]

CMD ["uvicorn", "fluctara.server:app", "--host", "0.0.0.0", "--port", "8000"]
