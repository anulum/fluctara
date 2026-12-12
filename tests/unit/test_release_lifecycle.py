# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Release and support event ordering
"""Exercise the offline lifecycle command with publication and replacement times."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from tools.release_lifecycle import main

# Use the web confirmation time as an example transition and announcement.
# The actual cutover and announcement times are unknown.
WEB_RELEASE = "2026-12-09T18:49:48Z"
CONFIRMATION = "2026-12-09T18:54:35Z"
WEB = ["web", "v0.3.3", WEB_RELEASE]
REPLACEMENT = ["--replacement", "v0.3.2", CONFIRMATION, CONFIRMATION]


def test_publication_is_independent_of_deployment(tmp_path: Path) -> None:
    """Check the release before and after the replacement of the previous web build."""
    first = tmp_path / "release.json"
    second = tmp_path / "confirmed.json"
    main([*WEB, str(first)])
    main([*WEB, str(second), *REPLACEMENT])
    public = json.loads(first.read_bytes())
    confirmed = json.loads(second.read_bytes())
    assert public["identifier"] == "pkg:npm/fluctara-app"
    assert public["updatedAt"] == WEB_RELEASE
    assert public["events"] == [
        {
            "id": 1,
            "type": "released",
            "version": "0.3.3",
            "effective": WEB_RELEASE,
            "published": WEB_RELEASE,
        }
    ]
    assert confirmed["updatedAt"] == CONFIRMATION
    ended, released = confirmed["events"]
    assert released == public["events"][0]
    assert ended["id"] == 2
    assert ended["type"] == "endOfSupport"
    assert ended["supportId"] == confirmed["definitions"]["support"][0]["id"]
    assert ended["versions"] == [{"range": "vers:npm/0.3.2"}]
    assert ended["effective"] == ended["published"] == CONFIRMATION
    with pytest.raises(FileExistsError):
        main([*WEB, str(first), *REPLACEMENT])
    assert json.loads(first.read_bytes()) == public


@pytest.mark.parametrize(
    ("tag", "published", "replacement", "reason"),
    [
        ("0.3.3", WEB_RELEASE, [], "stable tag"),
        ("v0.03.3", WEB_RELEASE, [], "stable tag"),
        ("v0.3.3", WEB_RELEASE[:-1], [], "UTC"),
        ("v0.3.3", "2026-02-29T18:49:48Z", [], "calendar"),
        ("v0.3.3", WEB_RELEASE, ["v0.3.3", CONFIRMATION, CONFIRMATION], "older"),
        ("v0.3.3", WEB_RELEASE, ["v0.3.10", CONFIRMATION, CONFIRMATION], "older"),
        ("v0.3.3", WEB_RELEASE, ["v0.3.2", "2026-12-09T18:49:44Z", CONFIRMATION], "chronology"),
        ("v0.3.3", WEB_RELEASE, ["v0.3.2", CONFIRMATION, WEB_RELEASE], "chronology"),
    ],
)
def test_invalid_input_cannot_create_a_declaration(
    tmp_path: Path, tag: str, published: str, replacement: list[str], reason: str
) -> None:
    """Reject ambiguous release identities and inconsistent clocks before writing."""
    path = tmp_path / "rejected.json"
    args = ["api", tag, published, str(path)]
    if replacement:
        args.extend(["--replacement", *replacement])
    with pytest.raises(ValueError, match=reason):
        main(args)
    assert not path.exists()
