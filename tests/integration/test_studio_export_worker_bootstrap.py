# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Actual bounded Studio worker bootstrap CLI
"""Qualify fixed worker routing and finite startup arguments through real processes."""

import signal
import subprocess
import sys

import pytest

from fluctara.billing.resource_workers import inheritable_resource_worker_guard
from fluctara.studio.export_attempts import record_studio_export_attempt
from fluctara.studio.export_recovery import recover_studio_export
from tests.integration.test_studio_export_worker import WorkerStores, admitted
from tests.integration.test_studio_export_worker import stores as stores


@pytest.mark.parametrize("arguments", [[], ["invalid"], ["0"], ["21601"], ["1.5"]])
def test_bootstrap_cli_refuses_invalid_budget_without_entering_worker(arguments: list[str]) -> None:
    """Malformed or out-of-contract startup budgets fail silently before worker arguments."""
    result = subprocess.run(
        [sys.executable, "-m", "fluctara.studio.export_worker_bootstrap", *arguments],
        capture_output=True,
        timeout=120,
    )
    assert result.returncode == 2
    assert result.stdout == result.stderr == b""


@pytest.mark.parametrize("entry", ["execute", "bootstrap", "bootstrap-main"])
def test_fixed_cli_executes_original_owned_job_with_and_without_existing_alarm(
    stores: WorkerStores, entry: str
) -> None:
    """Real original worker and deadline bootstrap retain the same measured public artifact."""
    operation = admitted(stores)
    with inheritable_resource_worker_guard(
        stores.runtime.billing_path + ".studio-export", exclusive=True
    ) as guard:
        assert record_studio_export_attempt(
            stores.runtime.billing_path, "owner", operation, guard.descriptor
        )
        if entry == "bootstrap-main":
            command = [
                sys.executable,
                "-c",
                "from fluctara.studio.export_worker_bootstrap import main; main()",
            ]
        else:
            command = [sys.executable, "-m", "fluctara.studio.export_worker_" + entry]
        if entry != "execute":
            command.append(str(stores.runtime.job_seconds))
        command.extend(
            [
                "--runtime",
                stores.runtime.model_dump_json(),
                "--operation",
                operation,
                "--guard",
                str(guard.descriptor),
            ]
        )
        result = subprocess.run(
            command, capture_output=True, pass_fds=(guard.descriptor,), timeout=120
        )
    assert result.returncode == 0, result.stderr.decode()
    assert stores.jobs.job("owner", operation).state == "succeeded"
    receipt, data = stores.results.read("owner", operation)
    assert receipt.size == len(data) > 44


def test_bootstrap_does_not_extend_shorter_startup_alarm_after_imports(
    stores: WorkerStores,
) -> None:
    """A long original job keeps its shorter startup budget and releases only after exit."""
    operation = admitted(stores, duration=300.0)
    with inheritable_resource_worker_guard(
        stores.runtime.billing_path + ".studio-export", exclusive=True
    ) as guard:
        assert record_studio_export_attempt(
            stores.runtime.billing_path, "owner", operation, guard.descriptor
        )
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "fluctara.studio.export_worker_bootstrap",
                "1",
                "--runtime",
                stores.runtime.model_dump_json(),
                "--operation",
                operation,
                "--guard",
                str(guard.descriptor),
            ],
            capture_output=True,
            pass_fds=(guard.descriptor,),
            timeout=120,
        )
    assert result.returncode == -signal.SIGALRM
    job = recover_studio_export(stores.ledger, stores.results, stores.jobs, "owner", operation)
    assert job.state == "failed" and not stores.worker.run_once()
    assert stores.ledger.usage("owner", "exports", now=100).started == 0
    assert stores.ledger.usage("owner", "exports", now=100).reserved == 0
