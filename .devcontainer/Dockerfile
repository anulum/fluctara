# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Backend development container

FROM python:3.12.16-trixie@sha256:b6c8b3cdda79aab46623f5a2c4a2262cc0f01d430dd5aab7f704c6f39d4bb1ba AS python

# Match the C++ runtime needed by the native engine and ONNX Runtime.
FROM rust:1.100.1-trixie@sha256:df62ac7989cb1de3fe91497ed50fdb5148534baafcb75bdabef0a5f7b965f7a2
COPY --from=python /usr/local/ /usr/local/

RUN ldconfig \
    && groupadd --gid 1000 fluctara \
    && useradd --uid 1000 --gid fluctara --create-home --shell /bin/bash fluctara

ENV CARGO_HOME=/home/fluctara/.cargo \
    CARGO_TARGET_DIR=/home/fluctara/.cache/fluctara-target \
    PIP_DISABLE_PIP_VERSION_CHECK=1

USER 1000:1000
