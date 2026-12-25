# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Backend development container

FROM python:3.14.11-trixie@sha256:1a2244eb9c1f40330594e20bc12c862ec8c3aba4ad6f8d027305f24e5330f561 AS python

# Match the C++ runtime needed by the native engine and ONNX Runtime.
FROM rust:1.100.1-trixie@sha256:d8efef4176c256ac3b3a94cb964ce570e37906df5a818b4e8a0993a886b5932f
COPY --from=python /usr/local/ /usr/local/

RUN ldconfig \
    && groupadd --gid 1000 fluctara \
    && useradd --uid 1000 --gid fluctara --create-home --shell /bin/bash fluctara

ENV CARGO_HOME=/home/fluctara/.cargo \
    CARGO_TARGET_DIR=/home/fluctara/.cache/fluctara-target \
    PIP_DISABLE_PIP_VERSION_CHECK=1

USER 1000:1000
