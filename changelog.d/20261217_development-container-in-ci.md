<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — The development container is built and checked in CI
-->

# Added (2026-12-17 — the development container is built and checked in CI)

- A new CI job, `development-container`, uses the container the way an editor does:
  - it builds the image from `.devcontainer` with its pinned base images;
  - it runs the post-create command as the non-root development user over the checkout;
  - it then runs the environment checks CONTRIBUTING lists (`fluctara --version`, `ruff --version` and the `fluctara-types` Rust tests).
- Until now the container was only checked by a one-off replay on real hardware.
- A test keeps the job, `devcontainer.json`, the Dockerfile and CONTRIBUTING in step.
