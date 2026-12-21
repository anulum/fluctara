# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ClusterFuzzLite build image for the compiled program decoder
FROM gcr.io/oss-fuzz-base/base-builder-rust@sha256:51f55e3806c7f4d44e012d9bf054662428f58e68cfbf83c8d819cdef57fe08bd
COPY . $SRC/fluctara
WORKDIR $SRC/fluctara
COPY .clusterfuzzlite/build.sh $SRC/
