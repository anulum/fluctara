# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Studio independent process custody
"""Exercise database admission between interpreters with no shared Python locks."""

import json
import os
import selectors
import subprocess
import sys
import time
from pathlib import Path

import pytest
from sqlalchemy import Table, create_engine, select
from sqlalchemy.orm import Session

from fluctara.contracts.studio_project import (
    CreateStudioProject,
    StudioProjectContent,
    StudioSettings,
)
from fluctara.db.models import StudioProjectRecord, StudioRevisionRecord
from fluctara.studio.store import StudioStore

WORKER = r"""
import json, sys
from pathlib import Path
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from fluctara.contracts.studio_project import CreateStudioProject, ReviseStudioProject
from fluctara.studio.store import StudioStore, StudioConflict
url, project, key, content_json = sys.argv[1:]
engine = create_engine(url, connect_args={"timeout": 15} if url.startswith("sqlite:") else {})
with Session(engine) as db:
    store = StudioStore(db)
    assert store.get("owner", project).revision == 1
    print("READY", flush=True)
    assert sys.stdin.readline().strip() == "GO"
    request = ReviseStudioProject(idempotency_key=key, expected_revision=1,
        content=CreateStudioProject.model_validate_json(content_json).content)
    try:
        result = store.revise("owner", project, request)
        print(json.dumps({"status":"saved", "revision":result.revision,
            "sha256":result.sha256}), flush=True)
    except StudioConflict:
        print(json.dumps({"status":"conflict"}), flush=True)
engine.dispose()
"""


@pytest.mark.parametrize("startup_failure", [False, True])
@pytest.mark.parametrize("same_intent", [False, True])
def test_independent_process_revision_admission(
    studio_database_url: str,
    monkeypatch: pytest.MonkeyPatch,
    same_intent: bool,
    startup_failure: bool,
) -> None:
    """Two processes observe one head; retries converge and different intents cannot overwrite.

    Each configured dialect runs the same public store operations and history checks.
    PostgreSQL uses a fresh schema, including independent child connections.
    """
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-process-key")
    url = studio_database_url
    engine = create_engine(url)
    for model in (StudioProjectRecord, StudioRevisionRecord):
        table = model.__table__
        assert isinstance(table, Table)
        table.create(engine)
    initial = CreateStudioProject(
        idempotency_key="initial",
        content=StudioProjectContent(
            title="Process custody",
            settings=StudioSettings(generator="noise", parameters={"duration_s": 1}),
        ),
    )
    with Session(engine) as db:
        first = StudioStore(db).create("owner", initial)
    environment = {
        "PATH": os.defpath,
        "PYTHONPATH": str(Path(__file__).resolve().parents[2] / "src"),
        "FLUCTARA_PHI_ENCRYPTION_KEY": "synthetic-process-key",
    }
    processes: list[subprocess.Popen[str]] = []
    selector = selectors.DefaultSelector()
    try:
        for index in range(2):
            process = subprocess.Popen(
                [
                    sys.executable + ".missing"
                    if startup_failure and index == 1
                    else sys.executable,
                    "-c",
                    WORKER,
                    url,
                    first.project_id,
                    "shared" if same_intent else f"writer-{index}",
                    initial.model_dump_json(),
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=environment,
            )
            processes.append(process)
        # poll() confirms the actual processes; selectors bound the readiness read.
        streams = {}
        for process in processes:
            assert process.stdout is not None
            streams[process.stdout.fileno()] = process.stdout
            selector.register(process.stdout, selectors.EVENT_READ)
        deadline = time.monotonic() + 120
        ready = 0
        while ready < 2:
            remaining = deadline - time.monotonic()
            assert remaining > 0, "Studio child readiness timeout"
            for event, _mask in selector.select(remaining):
                assert streams[event.fd].readline().strip() == "READY"
                selector.unregister(event.fileobj)
                ready += 1
        for process in processes:
            assert process.stdin is not None
            process.stdin.write("GO\n")
            process.stdin.flush()
        results = []
        for process in processes:
            output, errors = process.communicate(timeout=120)
            assert process.returncode == 0, errors
            results.append(json.loads(output))
        if same_intent:
            assert results[0] == results[1]
            assert results[0]["status"] == "saved"
        else:
            assert sorted(result["status"] for result in results) == ["conflict", "saved"]
        with Session(engine) as db:
            assert StudioStore(db).get("owner", first.project_id).revision == 2
            assert StudioStore(db).get("owner", first.project_id, revision=1) == first
            assert len(db.scalars(select(StudioRevisionRecord)).all()) == 2
    except FileNotFoundError as error:
        assert startup_failure and len(processes) == 1
        assert error.filename == sys.executable + ".missing"
    finally:
        selector.close()
        for process in processes:
            if process.poll() is None:
                process.kill()
            process.communicate(timeout=120)
            assert process.poll() is not None
        engine.dispose()
