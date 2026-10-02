# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Community API registration records
"""Classified community registrations and their retained consumer contracts.

Disposition records are construction/consumer decisions, not evidence that a
capability is wired, medically validated or deployed. Route order remains in
:mod:`fluctara.api.v1.registry`; unconsumed operations inside IN_APP records
retain their own completion and qualification requirements.
"""

from __future__ import annotations

from fluctara.api.v1.surface_ledger import ProductArea as _A
from fluctara.api.v1.surface_ledger import RegistrationRecord as _R
from fluctara.api.v1.surface_ledger import SurfaceDisposition as _D

COMMUNITY_REGISTRATION_RECORDS: tuple[_R, ...] = (
    _R(
        "fluctara.api.v1.marketplacecompat",
        "router",
        _A.COMMUNITY,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Converge developer/plugin/version/install/review records with the "
            "approved partner programme and canonical marketplace. "
            "Catalogue/install records do not establish a signed executable "
            "runtime, billing or partner agreement."
        ),
    ),
    _R(
        "fluctara.api.v1.contentcompat",
        "router",
        _A.COMMUNITY,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Merge the reference content catalogue, favourites and playlists "
            "into the canonical library/programme workflow. Complete real "
            "media/playback and durable personal history; a play counter does "
            "not prove delivered content."
        ),
    ),
    _R(
        "fluctara.api.v1.notificationscompat",
        "router",
        _A.COMMUNITY,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Converge persistent inbox/preferences, alert rules, templates and "
            "escalation with /api/v1/notifications. Finish actual delivery and "
            "configuration authority; stored notification metadata is not "
            "email/push emission."
        ),
    ),
    _R(
        "fluctara.api.v1.multipersoncompat",
        "router",
        _A.COMMUNITY,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Converge persistent join-code rooms and leader session controls "
            "with /api/v1/sessions/group and /ws/group. Label "
            "participant-supplied biometric averages with their method; "
            "qualify actual multi-client synchronisation separately."
        ),
    ),
    _R(
        "fluctara.api.v1.collabmsgcompat",
        "router",
        _A.COMMUNITY,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Converge channels, messages, reactions, presence and notification "
            "preferences with /api/v1/collab. Finish durable "
            "membership/moderation/reporting/retention and real multi-client "
            "delivery; product scope is approved but no moderation policy is "
            "inferred."
        ),
    ),
    _R(
        "fluctara.api.v1.communitycompat",
        "router",
        _A.COMMUNITY,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Converge profiles, shared protocols, hosted rooms, challenges and "
            "self-reported progress with /api/v1/community and group sessions. "
            "Finish durable social identity, consent/moderation and actual "
            "multi-client delivery before app availability."
        ),
    ),
    _R(
        "fluctara.api.v1.content",
        "router",
        _A.COMMUNITY,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Bring the owned curated-content catalogue, ratings, favourites, "
            "history and playlists into the app library. Complete actual media "
            "and playback links with bounded persisted selection; stored plays "
            "are not output capture."
        ),
    ),
    _R(
        "fluctara.api.v1.collab",
        "router",
        _A.COMMUNITY,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Bring persisted channels/messages/reactions/search/presence into "
            "the approved Community workspace. Finish actual multi-client "
            "delivery, moderation/reporting/retention and membership lifecycle "
            "before exposure; configuration is not policy approval."
        ),
    ),
    _R(
        "fluctara.api.v1.groupsessions",
        "group_router",
        _A.COMMUNITY,
        _D.IN_APP,
    ),
    _R(
        "fluctara.api.v1.notifications",
        "router",
        _A.COMMUNITY,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Bring the persistent caller inbox/preferences/rules/escalations "
            "into the app notifications workflow. Preserve actual channel "
            "support and authority; queued or stored messages do not imply "
            "email/push delivery."
        ),
    ),
    _R(
        "fluctara.api.v1.marketplace",
        "router",
        _A.COMMUNITY,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Bring persistent developer/plugin/version/review/install records "
            "into the approved partner programme. Complete real signed "
            "runtime/install execution, billing and metering; a database "
            "install row is not an installed executable plugin."
        ),
    ),
    _R(
        "fluctara.api.v1.community",
        "router",
        _A.COMMUNITY,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Bring persisted profiles, shared protocols, hosted "
            "sessions/chat/challenges into Community. Complete "
            "consent/moderation, source-labelled shared content and actual "
            "multi-client lifecycle; reported social progress is not verified "
            "use or efficacy."
        ),
    ),
    _R(
        "fluctara.ws.notifications",
        "router",
        _A.COMMUNITY,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Connect the actual caller notification stream to the persistent "
            "app inbox/preferences and lifecycle. Verify real cross-worker "
            "delivery/reconnect with existing backplane; a stored inbox entry "
            "does not prove browser receipt or push emission."
        ),
    ),
    _R(
        "fluctara.ws.group_session",
        "router",
        _A.COMMUNITY,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Connect the persisted group-room stream to the app's "
            "/api/v1/sessions/group workflow. Verify multi-client "
            "leader/member/reconnect semantics and actual message delivery; "
            "room timestamps are not synchronised physiological or "
            "emitted-output timing."
        ),
    ),
)
"""Complete community registration classification."""
