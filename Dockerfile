# Stage 1: Build Rust extension
FROM rust:1.98.1-slim AS rust-builder

RUN apt-get update && apt-get install -y python3-dev python3-venv && rm -rf /var/lib/apt/lists/*

WORKDIR /build
COPY fluctara-rs/ fluctara-rs/

RUN python3 -m venv /opt/venv && \
    /opt/venv/bin/pip install maturin==1.15.0 && \
    cd fluctara-rs && \
    /opt/venv/bin/maturin build --release -o /wheels

# Stage 2: Python runtime
FROM python:3.12.14-slim

RUN groupadd -r fluctara && useradd -r -g fluctara fluctara

WORKDIR /app

COPY pyproject.toml .
COPY src/ src/

RUN pip install --no-cache-dir -e ".[all]"

COPY --from=rust-builder /wheels/*.whl /tmp/
RUN pip install --no-cache-dir /tmp/*.whl 2>/dev/null || true && rm -rf /tmp/*.whl

RUN mkdir -p /data && chown fluctara:fluctara /data

EXPOSE 8000

ENV FLUCTARA_DB_PATH=/data/fluctara.db
ENV FLUCTARA_HOST=0.0.0.0
ENV FLUCTARA_LOG_LEVEL=INFO

VOLUME ["/data"]

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')" || exit 1

USER fluctara

CMD ["uvicorn", "fluctara.server:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
