# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Collab invitation tests
"""Private and direct channel membership by invitation (``/api/v1/collab``).

``POST /channels/{id}/join`` used to add anyone who knew a channel's id, private and direct
included, and no route removed a member or withdrew access. Owner decision 2026-11-23: a member
invites, the invitee sees their invitations and joins with one, the inviter or the creator may
revoke it, the creator may remove a member, and a direct channel holds two people.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_engine = create_engine(
    "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
)
_Session = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)


def _session() -> Iterator[Any]:
    db = _Session()
    try:
        yield db
    finally:
        db.close()


_app = create_app()
_app.dependency_overrides[get_db] = _session
_BASE = "/api/v1/collab"


@pytest.fixture(autouse=True)
def _fresh_db() -> Iterator[None]:
    Base.metadata.drop_all(bind=_engine)
    Base.metadata.create_all(bind=_engine)
    yield


def _as(user_id: str) -> TestClient:
    client = TestClient(_app)
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return client


def _channel(owner: TestClient, channel_type: str, name: str = "team") -> str:
    r = owner.post(f"{_BASE}/channels", json={"name": name, "channel_type": channel_type})
    assert r.status_code == 200, r.text
    return str(r.json()["channel_id"])


def _invite(caller: TestClient, cid: str, invitee: str) -> Any:
    return caller.post(f"{_BASE}/channels/{cid}/invitations", json={"user_id": invitee})


def _members(caller: TestClient, cid: str) -> list[str]:
    r = caller.get(f"{_BASE}/channels/{cid}")
    assert r.status_code == 200, r.text
    return list(r.json()["members"])


class TestPrivateChannelJoin:
    """Joining a private channel takes a pending invitation."""

    def test_knowing_the_id_no_longer_admits_anyone(self) -> None:
        """Knowing the id no longer admits anyone."""
        owner, mallory = _as("owner"), _as("mallory")
        cid = _channel(owner, "private")

        assert mallory.post(f"{_BASE}/channels/{cid}/join").status_code == 404
        assert mallory.get(f"{_BASE}/channels/{cid}").status_code == 404
        assert _members(owner, cid) == ["owner"]

    def test_an_invitee_sees_the_invitation_and_joins_with_it_once(self) -> None:
        """An invitee sees the invitation and joins with it once."""
        owner, guest = _as("owner"), _as("guest")
        cid = _channel(owner, "private", "planning")
        owner.post(f"{_BASE}/messages", json={"channel_id": cid, "content": "welcome"})

        invited = _invite(owner, cid, "guest")
        assert invited.status_code == 200
        assert invited.json()["invited"] == {"guest": "owner"}
        assert guest.get(f"{_BASE}/invitations").json() == {
            "invitations": [
                {
                    "channel_id": cid,
                    "name": "planning",
                    "channel_type": "private",
                    "invited_by": "owner",
                }
            ]
        }
        joined = guest.post(f"{_BASE}/channels/{cid}/join")

        assert joined.status_code == 200
        assert joined.json()["members"] == ["owner", "guest"]
        assert joined.json()["invited"] == {}
        assert guest.get(f"{_BASE}/invitations").json() == {"invitations": []}
        messages = guest.get(f"{_BASE}/channels/{cid}/messages").json()["messages"]
        assert [m["content"] for m in messages] == ["welcome"]

    def test_a_member_who_left_needs_a_new_invitation(self) -> None:
        """A member who left needs a new invitation."""
        owner, guest = _as("owner"), _as("guest")
        cid = _channel(owner, "private")
        _invite(owner, cid, "guest")
        guest.post(f"{_BASE}/channels/{cid}/join")

        assert guest.post(f"{_BASE}/channels/{cid}/leave").status_code == 200
        assert guest.post(f"{_BASE}/channels/{cid}/join").status_code == 404
        assert _invite(owner, cid, "guest").status_code == 200
        assert guest.post(f"{_BASE}/channels/{cid}/join").status_code == 200

    def test_a_member_rejoining_keeps_one_seat(self) -> None:
        """A member rejoining keeps one seat."""
        owner = _as("owner")
        cid = _channel(owner, "private")

        assert owner.post(f"{_BASE}/channels/{cid}/join").json()["members"] == ["owner"]


class TestInvite:
    """Who may invite whom, and into which channels."""

    def test_any_member_may_invite(self) -> None:
        """Any member may invite."""
        owner, guest = _as("owner"), _as("guest")
        cid = _channel(owner, "private")
        _invite(owner, cid, "guest")
        guest.post(f"{_BASE}/channels/{cid}/join")

        assert _invite(guest, cid, "third").json()["invited"] == {"third": "guest"}

    def test_someone_who_cannot_see_the_channel_gets_404(self) -> None:
        """Someone who cannot see the channel gets 404."""
        owner = _as("owner")
        cid = _channel(owner, "private")

        assert _invite(_as("mallory"), cid, "friend").status_code == 404
        assert _invite(owner, "missing", "friend").status_code == 404

    def test_a_non_member_of_an_open_channel_gets_403(self) -> None:
        """A non member of an open channel gets 403."""
        cid = _channel(_as("owner"), "public")

        assert _invite(_as("visitor"), cid, "friend").status_code == 403

    @pytest.mark.parametrize("channel_type", ["public", "announcement"])
    def test_an_open_channel_takes_no_invitation(self, channel_type: str) -> None:
        """An open channel takes no invitation."""
        owner = _as("owner")
        cid = _channel(owner, channel_type)

        assert _invite(owner, cid, "friend").status_code == 400

    def test_a_member_or_a_pending_invitee_is_not_invited_again(self) -> None:
        """A member or a pending invitee is not invited again."""
        owner = _as("owner")
        cid = _channel(owner, "private")
        _invite(owner, cid, "guest")

        assert _invite(owner, cid, "guest").status_code == 400
        assert _invite(owner, cid, "owner").status_code == 400

    def test_a_direct_channel_holds_two_people(self) -> None:
        """A direct channel holds two people."""
        owner, peer = _as("owner"), _as("peer")
        cid = _channel(owner, "direct")

        assert _invite(owner, cid, "peer").status_code == 200
        assert _invite(owner, cid, "third").status_code == 400
        assert peer.post(f"{_BASE}/channels/{cid}/join").status_code == 200
        assert _members(owner, cid) == ["owner", "peer"]
        assert _invite(peer, cid, "third").status_code == 400

    @pytest.mark.parametrize("body", [{}, {"user_id": ""}])
    def test_an_invitation_names_a_user(self, body: dict[str, str]) -> None:
        """An invitation names a user."""
        owner = _as("owner")
        cid = _channel(owner, "private")

        assert owner.post(f"{_BASE}/channels/{cid}/invitations", json=body).status_code == 422


class TestRevoke:
    """Withdrawing a pending invitation."""

    def _setup(self) -> tuple[TestClient, TestClient, str]:
        owner, member = _as("owner"), _as("member")
        cid = _channel(owner, "private")
        _invite(owner, cid, "member")
        member.post(f"{_BASE}/channels/{cid}/join")
        _invite(member, cid, "guest")
        return owner, member, cid

    def test_the_inviter_revokes_and_the_invitee_can_no_longer_join(self) -> None:
        """The inviter revokes and the invitee can no longer join."""
        _, member, cid = self._setup()

        revoked = member.delete(f"{_BASE}/channels/{cid}/invitations/guest")

        assert revoked.status_code == 200
        assert revoked.json()["invited"] == {}
        assert _as("guest").get(f"{_BASE}/invitations").json() == {"invitations": []}
        assert _as("guest").post(f"{_BASE}/channels/{cid}/join").status_code == 404

    def test_the_creator_may_revoke_another_members_invitation(self) -> None:
        """The creator may revoke another members invitation."""
        owner, _, cid = self._setup()

        assert owner.delete(f"{_BASE}/channels/{cid}/invitations/guest").status_code == 200

    def test_another_member_may_not(self) -> None:
        """Another member may not."""
        owner, _, cid = self._setup()
        _invite(owner, cid, "other")
        _as("other").post(f"{_BASE}/channels/{cid}/join")

        assert _as("other").delete(f"{_BASE}/channels/{cid}/invitations/guest").status_code == 403

    def test_a_missing_invitation_or_hidden_channel_is_404(self) -> None:
        """A missing invitation or hidden channel is 404."""
        owner, _, cid = self._setup()

        assert owner.delete(f"{_BASE}/channels/{cid}/invitations/nobody").status_code == 404
        assert _as("mallory").delete(f"{_BASE}/channels/{cid}/invitations/guest").status_code == 404


class TestRemove:
    """The creator removing a member from a private channel."""

    def _private_with(self, member: str) -> tuple[TestClient, str]:
        owner = _as("owner")
        cid = _channel(owner, "private")
        _invite(owner, cid, member)
        _as(member).post(f"{_BASE}/channels/{cid}/join")
        return owner, cid

    def test_the_creator_removes_a_member_who_loses_access(self) -> None:
        """The creator removes a member who loses access."""
        owner, cid = self._private_with("guest")

        removed = owner.delete(f"{_BASE}/channels/{cid}/members/guest")

        assert removed.status_code == 200
        assert removed.json()["members"] == ["owner"]
        guest = _as("guest")
        assert guest.get(f"{_BASE}/channels/{cid}/messages").json() == {"messages": []}
        assert guest.post(f"{_BASE}/channels/{cid}/join").status_code == 404

    def test_only_the_creator_may_remove(self) -> None:
        """Only the creator may remove."""
        owner, cid = self._private_with("guest")
        _invite(owner, cid, "other")
        _as("other").post(f"{_BASE}/channels/{cid}/join")

        assert _as("guest").delete(f"{_BASE}/channels/{cid}/members/other").status_code == 403

    def test_the_creator_is_not_removed(self) -> None:
        """The creator is not removed."""
        owner, cid = self._private_with("guest")

        assert owner.delete(f"{_BASE}/channels/{cid}/members/owner").status_code == 400

    @pytest.mark.parametrize("channel_type", ["public", "direct"])
    def test_open_and_direct_channels_have_no_removal(self, channel_type: str) -> None:
        """Open and direct channels have no removal."""
        owner = _as("owner")
        cid = _channel(owner, channel_type)

        assert owner.delete(f"{_BASE}/channels/{cid}/members/someone").status_code == 400

    def test_a_non_member_or_hidden_channel_is_404(self) -> None:
        """A non member or hidden channel is 404."""
        owner, cid = self._private_with("guest")

        assert owner.delete(f"{_BASE}/channels/{cid}/members/nobody").status_code == 404
        assert _as("mallory").delete(f"{_BASE}/channels/{cid}/members/guest").status_code == 404


class TestNoOracle:
    """A private channel the caller is not in answers exactly as a missing one."""

    def test_leaving_a_hidden_channel_reveals_nothing(self) -> None:
        """Leaving a private channel one is not in is 404, like a missing channel."""
        owner = _as("owner")
        cid = _channel(owner, "private")
        _invite(owner, cid, "guest")
        mallory = _as("mallory")

        hidden = mallory.post(f"{_BASE}/channels/{cid}/leave")
        missing = mallory.post(f"{_BASE}/channels/missing/leave")

        assert hidden.status_code == missing.status_code == 404
        assert hidden.json() == missing.json()
        assert _members(owner, cid) == ["owner"]

    @pytest.mark.parametrize("blank", ["", "   "])
    def test_a_blank_invitee_is_refused(self, blank: str) -> None:
        """An invitation must name a non-blank user id."""
        owner = _as("owner")
        cid = _channel(owner, "private")

        assert _invite(owner, cid, blank).status_code == 422
