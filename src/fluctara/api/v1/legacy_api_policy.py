# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Legacy API Policy
"""Govern the retained customer-visible compatibility router families.

The policy is deliberately fail-closed. A compatibility router registration is
not governed until it has an explicit decision, owner, review date, route count,
and hash of its method/path contract. Runtime route-hit telemetry is not
available, so the inventory records that limitation instead of inventing usage.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from fastapi import APIRouter
from starlette.routing import BaseRoute, Route


class CompatibilityDecision(StrEnum):
    """Allowed lifecycle decisions for a compatibility family."""

    KEEP = "keep"
    SUNSET = "sunset"


class ClientUsageEvidence(StrEnum):
    """Evidence available for current client use of a route family."""

    ROUTE_TELEMETRY_UNAVAILABLE_OWNER_KEEP = "route_telemetry_unavailable_owner_keep"


@dataclass(frozen=True, slots=True)
class CompatibilityFamilyPolicy:
    """Owner decision and immutable HTTP contract for one router registration."""

    module: str
    router_attribute: str
    implementation_module: str
    route_prefix: str
    route_count: int
    route_contract_sha256: str
    decision: CompatibilityDecision
    decision_owner: str
    decision_date: date
    review_due: date
    usage_evidence: ClientUsageEvidence
    expires_on: date | None = None

    @property
    def selector(self) -> tuple[str, str]:
        """Return the lazy-registry selector governed by this record."""

        return self.module, self.router_attribute


def _route_contract_lines(routes: Iterable[object]) -> list[str]:
    contract: list[str] = []
    for route in routes:
        if isinstance(route, Route):
            methods = ",".join(sorted(route.methods or ()))
            contract.append(f"{methods} {route.path}")
            continue
        original_router = getattr(route, "original_router", None)
        if not isinstance(original_router, APIRouter):
            raise TypeError("compatibility policy supports REST routes only")
        contract.extend(_route_contract_lines(original_router.routes))
    return contract


def route_contract_sha256(routes: Iterable[BaseRoute]) -> str:
    """Hash the flattened HTTP method/path contract of a non-empty REST router."""

    contract = _route_contract_lines(routes)
    if not contract:
        raise ValueError("compatibility router must expose at least one route")
    return hashlib.sha256("\n".join(sorted(contract)).encode()).hexdigest()


def route_contract_count(routes: Iterable[BaseRoute]) -> int:
    """Count concrete REST routes after flattening included-router groups."""

    return len(_route_contract_lines(routes))


def validate_compatibility_policy(
    policies: Iterable[CompatibilityFamilyPolicy],
) -> tuple[str, ...]:
    """Return deterministic findings for malformed or ambiguous policy records."""

    findings: list[str] = []
    seen: set[tuple[str, str]] = set()
    records = tuple(policies)
    if not records:
        findings.append("compatibility policy has no families")
    for policy in records:
        selector = policy.selector
        if selector in seen:
            findings.append(f"duplicate compatibility selector: {selector!r}")
        seen.add(selector)
        if not policy.decision_owner.strip():
            findings.append(f"{selector!r}: decision owner is empty")
        if policy.review_due <= policy.decision_date:
            findings.append(f"{selector!r}: review date must follow decision date")
        if policy.decision is CompatibilityDecision.SUNSET:
            if policy.expires_on is None:
                findings.append(f"{selector!r}: sunset decision has no expiry")
            elif policy.expires_on <= policy.decision_date:
                findings.append(f"{selector!r}: expiry must follow decision date")
        if policy.route_count < 1:
            findings.append(f"{selector!r}: route count must be positive")
        if policy.route_prefix and not policy.route_prefix.startswith("/"):
            findings.append(f"{selector!r}: route prefix must be absolute")
        digest = policy.route_contract_sha256
        if len(digest) != 64 or any(character not in "0123456789abcdef" for character in digest):
            findings.append(f"{selector!r}: route contract hash is not lowercase SHA-256")
    return tuple(findings)


_DECISION_OWNER = "Miroslav Šotek"
_DECISION_DATE = date(2026, 8, 28)
_REVIEW_DUE = date(2027, 2, 28)

_POLICY_ROWS = (
    (
        "fluctara.api.v1.monitorcompat",
        "router",
        "/api/v2/monitor",
        9,
        "afd5e14bfd4a7c5764001db0beb2c84f6d57ff513c79f18767074f6296724c3d",
    ),
    (
        "fluctara.api.v1.closedloopcompat",
        "router",
        "/api/v2/closedloop",
        9,
        "b5945606ed522e2684081de92ebdc34447a9d47806be176b84290b105cab70ba",
    ),
    (
        "fluctara.api.v1.adaptivecompat",
        "router",
        "/api/v2/adaptive",
        9,
        "e1c9bef4d0d325785b8179565d415c3e4efabe27ee77451e1be2386ea8166500",
    ),
    (
        "fluctara.api.v1.clinicalprotocolscompat",
        "router",
        "/api/v3/clinical-protocols",
        12,
        "5b68478b0f4b9755ebda89929cf9037daf55c5e73cd43530f0a834625cac3cc0",
    ),
    (
        "fluctara.api.v1.advancedsleepcompat",
        "router",
        "/api/v3/advanced-sleep",
        9,
        "67710e5cfefb0c5c144edf1df1df2d105eb19ebe9a457c36f2129bf73048cae6",
    ),
    (
        "fluctara.api.v1.clinicalexpansioncompat",
        "router",
        "/api/v3/clinical-expansion",
        10,
        "ce1a507bb6db0c69236138dfe52b6c57f85721b8db0f3ce4cd12be4fec9536b5",
    ),
    (
        "fluctara.api.v1.aivoicecompat",
        "router",
        "/api/v3/ai-voice",
        5,
        "348d8b4863675c0bea69af285820b5ceff439f20abd5feeb9206f134b248a097",
    ),
    (
        "fluctara.api.v1.immersivecompat",
        "router",
        "/api/v3/immersive",
        6,
        "223c72db2a0d8013c7d0e6b18673effc3e16f7404daf7baae3e540fdf4df026f",
    ),
    (
        "fluctara.api.v1.voicecompat",
        "router",
        "/api/v3/voice",
        5,
        "484824fca47c4b59c4c2a9792c7720134584d4093da09a1a326556bfc71f282f",
    ),
    (
        "fluctara.api.v1.mobilepwacompat",
        "router",
        "/api/v3/mobile-pwa",
        6,
        "7cdfc73aaae0e70613f079ce6f4dd4f960e68a16dca34c96b584690d81f647e8",
    ),
    (
        "fluctara.api.v1.localizationcompat",
        "router",
        "/api/v3/localization",
        13,
        "df14cdb78f5a2a7138c51cd11e6ce2b81528e9c2a53e83cb5ee6166e62e509f8",
    ),
    (
        "fluctara.api.v1.featurestatuscompat",
        "router",
        "",
        7,
        "ed21e168a175bc56f36a07af235fc7ccb8548738a7694fefafa717c282d80457",
    ),
    (
        "fluctara.api.v1.spatialcompat",
        "router",
        "/api/v3/spatial",
        7,
        "155174928ca2356abe02f7f29e541d6cdc757f80d330aca1ef12c41631edbbf4",
    ),
    (
        "fluctara.api.v1.vibranaentrainmentcompat",
        "router",
        "/api/v2/vibrana-entrainment",
        7,
        "2a54dd5e2a7a1887137167b1d9ce4030a51a4693ceb26dc5b327fbce3ad45d83",
    ),
    (
        "fluctara.api.v1.focuscalmcompat",
        "router",
        "/api/v1/focuscalm",
        8,
        "44451f9d3d05231a8d21c5bd7d4be6878d80d48e39416ba11e23d8c23a54f909",
    ),
    (
        "fluctara.api.v1.apollocompat",
        "router",
        "/api/v1/apollo",
        10,
        # Re-pinned 2026-11-21: 632fa564 added POST /recommend so an HRV reading travels in
        # the request body; GET /recommend stays and refuses an `hrv` query parameter. Ten
        # routes, and the hash is the one measured from the router after that change.
        "6589c717ed8f215bb424fe2871c074f7892a61a921a540a67816ba4120fa1f8e",
    ),
    (
        "fluctara.api.v1.hardwarev2compat",
        "router",
        "/api/v3/hardware-v2",
        10,
        "5d200a033d6446bdf4f193ff9d812e83130360abcc77fe7e44661e86f5596667",
    ),
    (
        "fluctara.api.v1.xrcompat",
        "router",
        "/api/v3/xr",
        11,
        "ea97e4f37f191419299da80606cff5d8c7f2fdc278d692d685d855bf4d822a3f",
    ),
    (
        "fluctara.api.v1.cgmcompat",
        "router",
        "/api/v2/cgm",
        13,
        "1ab7df658586c463825835d9148402bbad1401101bcb3c23856578c04f6bb842",
    ),
    (
        "fluctara.api.v1.webxrcompat",
        "router",
        "/api/v3/webxr",
        16,
        "fffd0445c1fcabe4cf5fb70126528a61be279ad461641d7bf4b789b50af4da12",
    ),
    (
        "fluctara.api.v1.devicescompat",
        "router_v1",
        "/api/v1/devices",
        11,
        "5fbe281cbe7d57a074be1d6ce3b80763c9180f592daa03f64b565e060ea0128f",
    ),
    (
        "fluctara.api.v1.devicescompat",
        "router_v3",
        "/api/v3/devices",
        18,
        "3efb239f1161e76f4170c06f834b3d826e99cd35eb069ad21c61ef80d2b6f25e",
    ),
    (
        "fluctara.api.v1.coachcompat",
        "router_v2",
        "/api/v2/coach",
        12,
        "25b2a6f4f8bb2908926369011f669c5b559ef264d22e15b110852cab91620a0d",
    ),
    (
        "fluctara.api.v1.coachcompat",
        "router_v3",
        "/api/v3/coach",
        6,
        "39d39e8d513ff68d5ecd73a87b2a2cc52addbb9a13e94190d4c04ca8f8c5cb9d",
    ),
    (
        "fluctara.api.v1.aicontentcompat",
        "router",
        "/api/v5/ai-content",
        8,
        "00dc235c0db008b697c2019c24217854b3357f5cd943a82481b4fe73eca33c10",
    ),
    (
        "fluctara.api.v1.aicompat",
        "router",
        "/api/v3/ai",
        13,
        "7d17eb47e20b065d35395ca50c075bb643ae616fcf1b3c49f654423638840b9d",
    ),
    (
        "fluctara.api.v1.advancedaicompat",
        "router",
        "/api/v3/advanced-ai",
        14,
        "e9c3f1385d30ad0ef9c7cc88399c8558bea7117d737b5b76280ee9faa5d86cd2",
    ),
    (
        "fluctara.api.v1.aigencompat",
        "router",
        "/api/v3/ai-gen",
        15,
        "1fd3179acf063c03c2c6624ee06053a3d6525367bfb6686e29de1dbc5049606d",
    ),
    (
        "fluctara.api.v1.analyticscompat",
        "router",
        "/api/v3/analytics",
        24,
        "f2869360fb9a720af3710aebc0077c6c345a0ae6d075e48713d672cf81259a21",
    ),
    (
        "fluctara.api.v1.healthanalyticscompat",
        "router",
        "/api/v3/health-analytics",
        20,
        "4f32cecfea0735d3955c0fb43d958c741bab1da0a3e77221adbb943ff0f3c1f5",
    ),
    (
        "fluctara.api.v1.wellnessaicompat",
        "router",
        "/api/v3/wellness-ai",
        20,
        "7f460e8eba606eae632a3ffd2ce5253636f3642f58a7b3514b4d5364a790822c",
    ),
    (
        "fluctara.api.v1.parameterscompat",
        "router",
        "/api/v3/parameters",
        17,
        "c6a5e0e88b44944ad6d0360fec9a80cbbf22295d4d75accb6215739872158791",
    ),
    (
        "fluctara.api.v1.multiprotocolentrainmentcompat",
        "router",
        "/api/v2/phase14",
        17,
        "43e2431ce4e6457d048d04014517d75effd7783b0e0c862ae1488aff1c8ce2f9",
    ),
    (
        "fluctara.api.v1.protocolscompat",
        "router",
        "/api/v2/protocols",
        11,
        "10bd0844e46403c03e188268700ff33db9d080cba90bd33b7a0e2099cabc65da",
    ),
    (
        "fluctara.api.v1.naturallanguagecompat",
        "router",
        "/api/v2/natural-language",
        7,
        "0c9e7d1a9e9c3846cf6be1f7b88ba193564daba5c293549a8992df35436b2eb1",
    ),
    (
        "fluctara.api.v1.datacompat",
        "router",
        "/api/v3/data",
        10,
        "d24fa4d1406e0dd87b6f92c4dd227403976b955b78d8232d42122f5813b8f7bd",
    ),
    (
        "fluctara.api.v1.reportingcompat",
        "router",
        "/api/v3/reporting",
        20,
        "135196fe705ac87de8bdcba793c324e34047fe435a40ac378848217efb1c0585",
    ),
    (
        "fluctara.api.v1.clinicalcorecompat",
        "router",
        "/api/v3/clinical-core",
        10,
        "0ad4d91d6af045a4afb0e15a46fde3b99060b980fb9cdbbe715d595c95ac9de2",
    ),
    (
        "fluctara.api.v1.researchcorecompat",
        "router",
        "/api/v3/research-core",
        11,
        "fa2160c5ddf5faf8fbfbd31ac74e04c27afd6b3cb27c440524a77f03bb28cd83",
    ),
    (
        "fluctara.api.v1.clinicalcertcompat",
        "router",
        "/api/v3/clinical-cert",
        13,
        "aa4969443317a7a892d1812eb86ed0a03aa2ddd075c7efbc8003285fed856880",
    ),
    (
        "fluctara.api.v1.researchcompat",
        "router",
        "/api/v3/research",
        25,
        "be4c1742c02b3d335888b25383d01824e53864e41fbbf74b905ff2fe6bc0d416",
    ),
    (
        "fluctara.api.v1.clinicalcompat",
        "router",
        "/api/v3/clinical",
        24,
        "7371d7b9c0c926eec909f21442e10fe25a6f61ff174354a4b0aae39c1b68c4f4",
    ),
    (
        "fluctara.api.v1.genuscompat",
        "router",
        "/api/v5/genus",
        6,
        "b4ad8837bc5ff3a3963ea0b3df441c2c848abf670ef82c606f2c63b95edd8efd",
    ),
    (
        "fluctara.api.v1.scipcompat",
        "router",
        "/api/v3/scip",
        36,
        "16c201071dd80ad3207c836a6a4dcf43903d073263116572df9574b2613a2e9a",
    ),
    (
        "fluctara.api.v1.hubcompat",
        "router_v4",
        "/api/v4",
        6,
        "59437eea3e3929c14e9f45c64b925d2315828531a5af1acc72c11f05ad0c1157",
    ),
    (
        "fluctara.api.v1.hubcompat",
        "router_v3_hub",
        "/api/v3/hub",
        1,
        "91d4d8809fa39cad7ac9af7c8467b35b8ff0d1a3880c810b0337e98207646507",
    ),
    (
        "fluctara.api.v1.scpncompat",
        "router",
        "/api/v3/scpn",
        4,
        "2a6df310469156d7dcd7170350b053d232519f14f9db96ee3266a757f00af7ff",
    ),
    (
        "fluctara.api.v1.ssgfcompat",
        "router",
        "/api/v3/ssgf",
        4,
        "17d61d55956aaed2d58a32f86a2fa985fad401c494bfc6990706c070e2ed29aa",
    ),
    (
        "fluctara.api.v1.mobilecompat",
        "router",
        "/api/v3/mobile",
        1,
        "74c4e6d34fb942680316439528ca16ac352c05d62d191200a8d3a7dbe1184632",
    ),
    (
        "fluctara.api.v1.enterprisecompat",
        "router",
        "/api/v3/enterprise",
        1,
        "e0c939bf1a657cab8beacdf958634aab475ac2c067ff5043476571bad9e43611",
    ),
    (
        "fluctara.api.v1.cloudcompat",
        "router",
        "/api/v3/cloud",
        9,
        "2021df18c29d8ee2abbee49bbae7a4bf172d55dd436828cf40d63b73b34f2eaa",
    ),
    (
        "fluctara.api.v1.monitoringcompat",
        "router",
        "/api/v2/monitoring",
        3,
        "ed104a05ca19bc71b9622127bb0adf2eefe43082798e92a074c6a63136c48d63",
    ),
    (
        "fluctara.api.v1.developercompat",
        "router",
        "/api/v3/developer",
        6,
        "84df6489958e6a1a21ad5e02587c772c7c33b10ba9c12239a0472c19c4398ffa",
    ),
    (
        "fluctara.api.v1.partnerscompat",
        "router",
        "/api/v4/partners",
        8,
        "4fc1402557a5b9f77a915ec0c9aab291eb9e9b0990a2d114a85a0439fbce105e",
    ),
    (
        "fluctara.api.v1.authv3compat",
        "router",
        "/api/v3/auth",
        11,
        "fbba6924478561f0e07d82dad7340bc659118ff8caa13df97794b0131ffb80a7",
    ),
    (
        "fluctara.api.v1.marketplacecompat",
        "router",
        "/api/v3/marketplace",
        24,
        "4f014ece386393a26f248469453305ae00bc61c60e965f4eff1aafe8c80fd6e4",
    ),
    (
        "fluctara.api.v1.contentcompat",
        "router",
        "/api/v3/content",
        15,
        "216d64dcf5d05d5e9ddcbf101f3093945d00cdae0c96d70437ce6ea061c12232",
    ),
    (
        "fluctara.api.v1.notificationscompat",
        "router",
        "/api/v3/notifications",
        23,
        "52b47c34de85328aa7b40f1b8875d8d589f88717188d2dca453bcb5e186ddf38",
    ),
    (
        "fluctara.api.v1.federatedcompat",
        "router",
        "/api/v3/federated",
        16,
        "9630efa0730543f74a794ad8d86e3f8317d7849ccdb465ab95270af95a54f915",
    ),
    (
        "fluctara.api.v1.globalcompat",
        "router",
        "/api/v3/global",
        19,
        "2faed0d2310abf9dca1805870928b8bd0f44fc26b51186cdecb0e66f64e8043d",
    ),
    (
        "fluctara.api.v1.cgpenhancedcompat",
        "router",
        "/api/v2/cgp-enhanced",
        9,
        "c15f547d348cde0dbafae4920815c5047f66f57004a0caefeb76ec01670c7cbb",
    ),
    (
        "fluctara.api.v1.cgmreportcompat",
        "cgm_report_router",
        "/api/v2/cgm-report",
        3,
        "213a823311a599e4337d946d439119d8cb83ca07f32c621e8455e304ec4d4981",
    ),
    (
        "fluctara.api.v1.tenantcompat",
        "router",
        "/api/v3/tenant",
        20,
        "56bbf514e6c8c923d0c49644bd980be002d2a8a03fc2182bfc55053f4c14332f",
    ),
    (
        "fluctara.api.v1.multipersoncompat",
        "router",
        "/api/v2/multiperson",
        11,
        "989f34c7b7879cfbb2ef4221e6dd39b386df199f4439aacd265a60e745b2d965",
    ),
    (
        "fluctara.api.v1.sdkcorecompat",
        "router",
        "/api/v3/sdk-core",
        15,
        "f6ef3c80fcc2161bad06cc7e623b6ca5cbaf1342d9046569e9b14091d7b19d06",
    ),
    (
        "fluctara.api.v1.cymaticscompat",
        "router",
        "/api/v3/cymatics",
        9,
        "a6b098646c776594288fdb1793fb9c43f17efdfef7bbf915459039f598032512",
    ),
    (
        "fluctara.api.v1.cosmiccompat",
        "router",
        "/api/v3/cosmic",
        26,
        "3a405ba23abe42cd6170457a6cd214985f1880f8effa9b1832de4963e6de24d4",
    ),
    (
        "fluctara.api.v1.cosmiccompat",
        "router_v1",
        "/api/v1/cosmic",
        19,
        "76efadc98a5472cc8452d162ea78603bacc0b50ed41ba230943aacfe7a321924",
    ),
    (
        "fluctara.api.v1.sdkcompat",
        "router",
        "/api/v3/sdk",
        26,
        "a80897ec3307f645fabfdb734649952a2ad2320c0b9624bc840e0d19c6c231a4",
    ),
    (
        "fluctara.api.v1.collabmsgcompat",
        "router",
        "/api/v3/collab-msg",
        30,
        "7b6b5b1d501a6eecf17483722a0e3994931899b5624fdfff81a2af86f4530379",
    ),
    (
        "fluctara.api.v1.i18ncompat",
        "router",
        "/api/v3/i18n",
        29,
        "b53a1447abc487bcae27434ab8259aff57ceeb58b429107570710ab90c04c40c",
    ),
    (
        "fluctara.api.v1.therapycompat",
        "router",
        "/api/v3/therapy",
        32,
        "62af5ade2e58b5ec1cd3403d5b39a2efd2d215bf71f7a274a23d8f788275d1fd",
    ),
    (
        "fluctara.api.v1.gamificationcompat",
        "router",
        "/api/v3/gamification",
        29,
        "88bdacf58fcb1db57989a240d361762fc89745d139bc3d0c229b0f501f5556ad",
    ),
    (
        "fluctara.api.v1.communitycompat",
        "router",
        "/api/v3/community",
        30,
        # Re-pinned 2026-09-16: the leaderboard fix in 16a49171 renamed the path parameter
        # of GET /challenges/user/{path_user_id} so the route binds the caller. Thirty
        # routes still, and the hash is the one measured from the router after that change.
        "d56ac4959d376440f5a1989613008a5a7f1aa29e6267ebdf86864510ab47232e",
    ),
    (
        "fluctara.api.v1.adaptiveprotocolcompat",
        "router",
        "/api/v2/phase14",
        8,
        "f3caaf3e8dd944b130e4f842134b8d0f52ee1efd560c8197d5b61ba9f933e07a",
    ),
    (
        "fluctara.api.v1.generationcompat",
        "router",
        "",
        5,
        "7d7cfed3951a71bd17bedbedf4e6210899a15247714dab7927ff1f7ac9eaa249",
    ),
)

_WRAPPED_POLICY_ROWS = (
    (
        "fluctara.api.v1.wearables",
        "router",
        "fluctara.api.v1.wearablescompat",
        "",
        67,
        "a80ffb4ecc870bebddf15ffec28a6c6f11c9fe595d307cc0bcc2210846415467",
    ),
    (
        "fluctara.api.v1.eeg",
        "router",
        "fluctara.api.v1.eeg_compat",
        "/api/v2/eeg",
        8,
        "184d22093957d39dc102dc1f96a30f30f0c13f6c6d0c19c059f3bccc9e82f7a5",
    ),
    (
        "fluctara.api.v1.effectiveness",
        "router",
        "fluctara.api.v1.effectiveness_compat",
        "/api/v2/effectiveness",
        8,
        "6c372ca5a7770462a36e747428eb077d53b7158bf362a0a73b14025f05a41a46",
    ),
    (
        "fluctara.api.v1.gamma",
        "router",
        "fluctara.api.v1.gamma_compat",
        "/api/v2/gamma",
        16,
        "f07ad02ed19ea11f540a3ef5e64dd74e304c3b68b73ae0e0ac777398dd4442fd",
    ),
)


_HISTORICAL_FAMILY_POLICIES: tuple[CompatibilityFamilyPolicy, ...] = tuple(
    CompatibilityFamilyPolicy(
        module=module,
        router_attribute=router_attribute,
        implementation_module=module,
        route_prefix=route_prefix,
        route_count=route_count,
        route_contract_sha256=route_contract_hash,
        decision=CompatibilityDecision.KEEP,
        decision_owner=_DECISION_OWNER,
        decision_date=_DECISION_DATE,
        review_due=_REVIEW_DUE,
        usage_evidence=ClientUsageEvidence.ROUTE_TELEMETRY_UNAVAILABLE_OWNER_KEEP,
    )
    for module, router_attribute, route_prefix, route_count, route_contract_hash in _POLICY_ROWS
) + tuple(
    CompatibilityFamilyPolicy(
        module=module,
        router_attribute=router_attribute,
        implementation_module=implementation_module,
        route_prefix=route_prefix,
        route_count=route_count,
        route_contract_sha256=route_contract_hash,
        decision=CompatibilityDecision.KEEP,
        decision_owner=_DECISION_OWNER,
        decision_date=_DECISION_DATE,
        review_due=_REVIEW_DUE,
        usage_evidence=ClientUsageEvidence.ROUTE_TELEMETRY_UNAVAILABLE_OWNER_KEEP,
    )
    for (
        module,
        router_attribute,
        implementation_module,
        route_prefix,
        route_count,
        route_contract_hash,
    ) in _WRAPPED_POLICY_ROWS
)
"""Retained compatibility families approved by the product owner on 2026-08-28."""


@dataclass(frozen=True, slots=True)
class RetiredCompatibilityFamily:
    """Owner-approved retirement with an exact recoverable historical contract."""

    contract: CompatibilityFamilyPolicy
    retired_on: date
    archive_commit: str
    decision_owner: str


_RETIREMENTS: tuple[tuple[frozenset[str], date, str], ...] = (
    (
        frozenset(
            {
                "fluctara.api.v1.authv3compat",
                "fluctara.api.v1.developercompat",
                "fluctara.api.v1.partnerscompat",
                "fluctara.api.v1.hubcompat",
                "fluctara.api.v1.sdkcorecompat",
            }
        ),
        date(2026, 9, 5),
        "e12b270165b16e4f653d99f3c42d0a50d65ea392",
    ),
    # The owner's collective-sessions plan (2026-11-22): the multi-person rooms are folded
    # into /api/v1/sessions/group and /ws/group, and the duplicate surface goes.
    (
        frozenset({"fluctara.api.v1.multipersoncompat"}),
        date(2026, 11, 22),
        "b9e4d654deb324233e37c89e4da114b1f0213605",
    ),
)
"""Owner-approved retirements: the modules, the day, and a commit that still holds them."""

_RETIRED_MODULES = frozenset().union(*(modules for modules, _, _ in _RETIREMENTS))

RETIRED_COMPATIBILITY_FAMILIES: tuple[RetiredCompatibilityFamily, ...] = tuple(
    RetiredCompatibilityFamily(
        contract=policy,
        retired_on=retired_on,
        archive_commit=archive_commit,
        decision_owner=_DECISION_OWNER,
    )
    for modules, retired_on, archive_commit in _RETIREMENTS
    for policy in _HISTORICAL_FAMILY_POLICIES
    if policy.module in modules
)
"""Retired implementations exist only in Git history, outside the live registry."""

COMPATIBILITY_FAMILY_POLICIES: tuple[CompatibilityFamilyPolicy, ...] = tuple(
    policy for policy in _HISTORICAL_FAMILY_POLICIES if policy.module not in _RETIRED_MODULES
)
"""Active retained families after applying the owner's explicit retirements."""
