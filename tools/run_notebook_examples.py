#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Execute the maintained notebook examples

"""Run the repository notebooks using the current Python in an isolated directory."""

from __future__ import annotations

import json
import shutil
import sys
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import cast

from jupyter_client.kernelspec import KernelSpecManager
from jupyter_client.manager import AsyncKernelManager
from nbclient import NotebookClient
from nbformat import read
from nbformat.notebooknode import NotebookNode

_EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "notebooks"
_KERNEL_NAME = "fluctara-example"


def main() -> int:
    """Execute every notebook and propagate a missing example or cell failure."""
    with TemporaryDirectory(prefix="fluctara-notebooks-") as directory:
        workspace = Path(directory)
        examples = workspace / "notebooks"
        shutil.copytree(_EXAMPLES, examples)
        notebooks = sorted(examples.rglob("*.ipynb"))
        if not notebooks:
            print("No example notebooks were found", file=sys.stderr)
            return 1

        kernel = workspace / "kernels" / _KERNEL_NAME
        kernel.mkdir(parents=True)
        spec = {
            "argv": [sys.executable, "-m", "ipykernel_launcher", "-f", "{connection_file}"],
            "display_name": "Fluctara notebook examples",
            "language": "python",
            "metadata": {"supported_encryption": ["curve"]},
        }
        (kernel / "kernel.json").write_text(json.dumps(spec), encoding="utf-8")

        specs = KernelSpecManager(kernel_dirs=[str(kernel.parent)])
        # The pinned nbformat reader documents this signature without annotations.
        read_notebook = cast(Callable[[Path, int], NotebookNode], read)
        for notebook in notebooks:
            document = read_notebook(notebook, 4)
            if not any(cell.cell_type == "code" and cell.source.strip() for cell in document.cells):
                print(f"{notebook.name} has no executable cells", file=sys.stderr)
                return 1
            manager = AsyncKernelManager(
                kernel_name=_KERNEL_NAME,
                kernel_spec_manager=specs,
                connection_file=str(workspace / "kernel-connection.json"),
                transport_encryption="required",
            )
            client = NotebookClient(
                document,
                km=manager,
                timeout=180,
                startup_timeout=60,
                force_raise_errors=True,
            )
            print(f"Executing {notebook.relative_to(examples)}", flush=True)
            client.execute(cwd=str(notebook.parent), cleanup_kc=True)
            print(f"Executed {notebook.relative_to(examples)}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
