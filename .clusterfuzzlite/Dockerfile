# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ClusterFuzzLite build image for the compiled program decoder
FROM gcr.io/oss-fuzz-base/base-builder-rust@sha256:7fdc970718a07947e79c44590bd26503ed46eb7c691fbef0214f7a9278c1d089
COPY . $SRC/fluctara
WORKDIR $SRC/fluctara
COPY .clusterfuzzlite/build.sh $SRC/
