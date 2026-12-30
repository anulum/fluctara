# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Public static-site deployment gate
"""Validate the deployable Fluctara public landing shell with stdlib only."""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlparse

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.public_atlas_addresses import has_fragment, view_patterns

#: The root page is a welcome gate followed by the entry points into the topic
#: pages. The long-form explanations that used to live here as sections now live
#: at their own URLs, so their former ids became legacy anchors below rather
#: than required sections.
REQUIRED_SECTIONS = {
    "welcome",
    "what-it-is",
    "coherence",
    "explore",
    "prebuilt-programmes",
    "enter",
}
#: The topic pages, named here rather than imported from the generator. The gate
#: checks the built site against an independently stated expectation; importing
#: the generator's own list would only prove the generator agrees with itself.
#: Standalone documents that deliberately carry no primary navigation: the
#: error page and the two legal instruments, which are read on their own.
STANDALONE_DOCUMENTS = frozenset({"404.html", "privacy-policy.html", "terms.html"})
OFFER_PAGE_MARKER = "<!-- fluctara-page-kind: build-offer -->"
#: The sale state is declared in the page's own bytes, like its kind. An
#: offer carrying neither marker is refused rather than assumed to be a
#: preview: a page that lost its state marker would otherwise pass by
#: looking exactly like one that never had a purchase control.
OFFER_STATE_MARKERS = {
    "preview": "<!-- fluctara-offer-state: preview -->",
    "on_sale": "<!-- fluctara-offer-state: on_sale -->",
}

TOPIC_SLUGS = frozenset(
    {
        "about",
        "data-and-privacy",
        "developers",
        "evidence-architecture",
        "faq",
        "licence",
        "pricing",
        "safety",
        "sessions",
        "statistics",
        "technology",
        "visual",
    }
)
LEGACY_IDS = {
    "application",
    "architecture",
    "evidence-and-safety",
    "final-orientation",
    "how-it-works",
    "overview",
    "programmes-and-app",
    "research-and-experimental",
    "safety",
    "signal-showcase",
    "hero",
    "vision",
    "usecases",
    "protocols",
    "demo",
    "science",
    "technology",
    "audio-engine",
    "biometrics",
    "cli",
    "comparison",
    "research",
    "api",
    "devices",
    "examples",
    "benchmarks",
    "glossary",
    "citation",
    "license",
    "roadmap",
    "faq",
    "access",
    "team",
}
REQUIRED_CSP = {
    "default-src 'self'",
    # Audio is not served from this origin. The site is static on Pages and the
    # previews are on the media host, so every excerpt is a cross-origin load and
    # `default-src 'self'` blocks it with nothing shown to the visitor. Required
    # rather than optional: a page carrying a preview control and no media-src is
    # a play button that cannot work.
    "media-src 'self' https://app.fluctara.com",
    "script-src 'self'",
    "style-src 'self'",
    "connect-src 'none'",
    "object-src 'none'",
    "base-uri 'self'",
}
#: Sole public route permitted to widen ``connect-src`` from ``'none'`` to the
#: application host for the unauthenticated daily aggregate account count.
STATISTICS_CONNECT_PAGES = frozenset({"statistics/index.html"})
STATISTICS_CONNECT_SRC = ("https://app.fluctara.com",)
#: A page still carrying one of these was never finished. The generator already
#: refuses to write one, so this is the backstop for a page written by hand or
#: pasted in: a published seller name, registered address or governing law that
#: is a placeholder is worse than an absent page, because a buyer reads it as a
#: statement.
OWNER_PLACEHOLDER = "[[OWNER:"

STALE_OR_UNSAFE_COPY = {
    "verified by real-time eeg",
    "clinical protocols",
    "therapy & mental health",
    "consciousness-mediated healing",
    "supported devices",
    "healthapplication",
    "9,800+ tests",
    "2,100+ api operations",
    "560 python modules",
    "this website cannot talk to a server",
    "cannot be turned into a tracker",
    "cannot be reported anywhere",
    "browser-enforced zero tracking",
}
ALLOWED_EXTERNAL_HOSTS = {
    "api.fluctara.com",
    "app.fluctara.com",
    "fluctara.com",
    "orcid.org",
    "polar.sh",
    "pmc.ncbi.nlm.nih.gov",
    "www.cambridge.org",
    "www.anulum.li",
    "www.gnu.org",
}
# Allow only these cited research articles and licence terms on atlas pages.
ATLAS_REFERENCES = frozenset(
    {
        "https://creativecommons.org/licenses/by-sa/4.0/",
        "https://creativecommons.org/licenses/by/4.0/",
        "https://doi.org/10.1002/bem.22541",
        "https://doi.org/10.1038/s41598-020-73684-y",
        "https://doi.org/10.3390/diagnostics11020338",
        "https://doi.org/10.3390/s19071707",
        "https://doi.org/10.48539/HBM637.DWBM.744",
        "https://doi.org/10.48539/HBM833.WZWN.425",
        "https://doi.org/10.5281/zenodo.14901199",
    }
)

# Only these four documents may cite the protocol and access materials.
DEVICE_REFERENCE_PAGES = frozenset(
    {
        "sensory/devices/boards/index.html",
        "sensory/devices/signals/index.html",
        "sensory/devices/accounts/index.html",
        "sensory/devices/recordings/index.html",
    }
)

# Review exact destinations independently of the renderer. A source entry
# never gives a third-party host blanket access to other pages.
DEVICE_REFERENCES = frozenset(
    {
        "https://apolloneuro.com/",
        "https://brainbit.com/hardware-solutions/brainbit-headband/",
        "https://brainbit.com/hardware-solutions/callibri-sensors/",
        "https://brainflow.readthedocs.io/en/stable/SupportedBoards.html",
        "https://buy.lief.ai/",
        "https://ca.choosemuse.com/pages/muse-s-gen2",
        "https://choosemuse.com/blogs/news/athena-vs-muse-s-g2-the-biggest-brain-tech-upgrade-yet",
        "https://choosemuse.com/pages/sdk-partners",
        "https://choosemuse.com/policies/shipping-policy",
        "https://choosemuse.com/products/muse-2",
        "https://cloud.ouraring.com/docs",
        "https://cloud.ouraring.com/docs/authentication",
        "https://consumer.huawei.com/en/mobileservices/health/",
        "https://developer.apple.com/documentation/healthkit/authorizing-access-to-health-data",
        "https://developer.apple.com/health-fitness/",
        "https://developer.dexcom.com/docs/dexcom/getting-started/",
        "https://developer.garmin.com/gc-developer-program/enterprise/health-api/",
        "https://developer.huawei.com/consumer/en/doc/hms-guides/apply_kitservice-0000001050071707/",
        "https://developer.oymotion.com/gForcePro/gForcePro/",
        "https://developer.samsung.com/health/data/process.html",
        "https://developer.whoop.com/docs/developing/oauth/",
        "https://developer.whoop.com/docs/developing/overview/",
        "https://developer.withings.com/api-reference/",
        "https://developer.withings.com/developer-guide/v3/integration-guide/public-health-data-api/get-access/oauth-web-flow/",
        "https://developers.google.com/health/migration",
        "https://developers.google.com/health/policies/health-api-developer-user-data-policy",
        "https://docs.neuropawn.tech/knight-board/data-format/",
        "https://docs.neuropawn.tech/knight-board/imu/",
        "https://docs.neurosity.co/docs/overview/",
        "https://docs.openbci.com/Cyton/CytonDataFormat/",
        "https://docs.openbci.com/Ganglion/GanglionDataFormat/",
        "https://docs.openbci.com/Ganglion/GanglionSDK/",
        "https://docs.tryterra.co/introduction/account-setup-and-api-keys",
        "https://emotiv.gitbook.io/cortex-api",
        "https://fluctara.com/manual/latest/userguide/devices/",
        "https://focuscalm.com/",
        "https://focuscalm.com/pages/support",
        "https://github.com/Mentalab-hub/explorepy",
        "https://github.com/ShimmerResearch/shimmer3-firmware",
        "https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/brainflow_boards.cpp",
        "https://github.com/neuroidss/FreeEEG128-alpha",
        "https://github.com/neuroidss/FreeEEG32-beta",
        "https://github.com/oymotion/SynchroniSDKPython",
        "https://github.com/polarofficial/polar-ble-sdk/blob/master/Polar_SDK_License.txt",
        "https://github.com/sccn/liblsl/blob/dev/LICENSE",
        "https://help.apolloneuro.com/hc/en-us/articles/39481416733847-Frequently-Asked-Questions",
        "https://help.mendi.io/hc/en-gb/articles/23409197704476-Where-Do-You-Deliver-To",
        "https://help.mendi.io/hc/en-gb/articles/23409381176220-Does-Mendi-have-a-subscription",
        "https://kb.heartmath.com/en/inner-balance/inner-balance-faq",
        "https://labstreaminglayer.readthedocs.io/info/intro.html",
        "https://lief.ai/",
        "https://mentalab.com/about/",
        "https://neurosity.co/crown",
        "https://ouraring.com/",
        "https://sdk.brainbit.com/device-recommendation/",
        "https://sdk.brainbit.com/sdk2_overview/",
        "https://shop.openbci.com/products/cyton-biosensing-board-8-channel",
        "https://shop.openbci.com/products/cyton-daisy-biosensing-boards-16-channel",
        "https://shop.openbci.com/products/ganglion-board",
        "https://store.brainbit.com/en-nl/collections/hardware/products/brainbit-sdk",
        "https://store.brainbit.com/en-nl/collections/hardware/products/callibri-sdk",
        "https://store.google.com/us/category/watches_trackers",
        "https://support.ouraring.com/hc/en-us/articles/41056787356307-Supported-Countries",
        "https://support.whoop.com/s/article/Where-does-WHOOP-ship-to",
        "https://tryterra.co/",
        "https://tryterra.co/terms-of-service",
        "https://www.ant-neuro.com/products/eeg-solutions",
        "https://www.apple.com/watch/",
        "https://www.bluetooth.com/specifications/specs/health-thermometer-service-1-0/",
        "https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/HRS_v1.0/out/en/index-en.html",
        "https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/PLXS_v1.0.1/out/en/index-en.html",
        "https://www.dexcom.com/",
        "https://www.eightsleep.com/",
        "https://www.eightsleep.com/eu/bed-cooling-hsa/",
        "https://www.emotibit.com/",
        "https://www.emotiv.com/epoc-x",
        "https://www.emotiv.com/insight",
        "https://www.eno.fm/",
        "https://www.freestyle.abbott/",
        "https://www.garmin.com/en-GB/c/wearables-smartwatches/",
        "https://www.gtec.at/product/unicorn-hybrid-black-bci-platform/",
        "https://www.heartmath.com/products/",
        "https://www.librelinkup.com/",
        "https://www.librelinkup.com/articles/getting-started",
        "https://www.mendi.io/products/mendi",
        "https://www.movesense.com/docs/esw/gatt_sensordata_protocol/",
        "https://www.movesense.com/faq/",
        "https://www.movesense.com/product/movesense-flash/",
        "https://www.movesense.com/product/movesense-sensor-hr2/",
        "https://www.movesense.com/shop/",
        "https://www.movesense.com/terms/",
        "https://www.oymotion.com/en/product51/171",
        "https://www.pieeg.com/store/ironbci-32",
        "https://www.pieeg.com/store/pieeg",
        "https://www.polar.com/accesslink-api/",
        "https://www.polar.com/en/products/accessories/polar-verity-sense",
        "https://www.polar.com/en/sensors/h10-heart-rate-sensor",
        "https://www.samsung.com/uk/apps/samsung-health/",
        "https://www.samsung.com/us/apps/samsung-health/",
        "https://www.shimmersensing.com/product/shimmer3-gsr-unit/",
        "https://www.wellinks.com/legal/terms-of-services",
        "https://www.wellinks.com/spire",
        "https://www.whoop.com/",
        "https://www.withings.com/",
    }
)

SENSORY_INVENTORY_PAGES = frozenset(
    {
        "sensory/devices/index.html",
        "sensory/devices/eeg/index.html",
        "sensory/devices/sensors/index.html",
        "sensory/devices/outputs/index.html",
    }
)

#: Manufacturer product-page hosts permitted solely in the Sensory directory.
#: Stated independently of ``tools/public_sensory_content.py`` so the gate does
#: not merely agree with the generator.
SENSORY_MANUFACTURER_HOSTS = frozenset(
    {
        "apolloneuro.com",
        "brainbit.com",
        "ca.choosemuse.com",
        "choosemuse.com",
        "consumer.huawei.com",
        "focuscalm.com",
        "github.com",
        "developer.oymotion.com",
        "www.oymotion.com",
        "www.ant-neuro.com",
        "docs.neuropawn.tech",
        "mentalab.com",
        "www.pieeg.com",
        "www.eno.fm",
        "lief.ai",
        "neurosity.co",
        "ouraring.com",
        "shop.openbci.com",
        "store.google.com",
        "tryterra.co",
        "www.apple.com",
        "www.dexcom.com",
        "www.eightsleep.com",
        "www.emotibit.com",
        "www.emotiv.com",
        "www.freestyle.abbott",
        "www.garmin.com",
        "www.gtec.at",
        "www.heartmath.com",
        "www.mendi.io",
        "www.movesense.com",
        "www.polar.com",
        "www.samsung.com",
        "www.shimmersensing.com",
        "www.wellinks.com",
        "www.whoop.com",
        "www.withings.com",
    }
)
BYTE_BUDGETS = {
    "index.html": 45_000,
    # HYG-001 removed rules gated by 187 class names referenced by no site HTML
    # class attribute or JS, plus orphaned theme overrides, keyframes, and token. Measured on
    # 2026-09-01: 69,966 -> 35,356 bytes. Keep enough deliberate growth room
    # without allowing the retired stylesheet to accumulate again.
    "css/main.css": 40_000,
    "css/landing.css": 40_000,
    "css/topic.css": 20_000,
    # The preview player, lifted out of landing.css so an offer page can style
    # the panel its own button opens without inheriting the landing page's
    # identity. landing.css fell from 35,898 to 29,879 bytes in the move.
    "css/preview.css": 12_000,
    # The language selector and the type of translated pages, lifted out of main.css so the
    # English site does not carry rules only the assembled language editions use.
    "css/editions.css": 2_000,
    "js/boot.js": 500,
    "js/main.js": 20_000,
    "js/fx.js": 9_500,
    # Raised from 32,000 on 2026-08-30. The file carries no dead code — every
    # function it defines is reached, and one unused constant remains — so the
    # 1,200 bytes are the bound each round figure is drawn inside plus the line
    # that tells a visitor which figures play here and are not put in a file.
    # Both keep the browser and the renderer drawing the same picture, which is
    # what the budget exists to protect; it is not there to force them apart.
    "js/preview.js": 34_000,
    "js/statistics.js": 4_000,
}


_VOID_HTML_TAGS: frozenset[str] = frozenset(
    {
        "area",
        "base",
        "basefont",
        "bgsound",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)
# WHATWG HTML5 §13.2.6.4.4 ("in head" insertion mode) metadata elements.
_HEAD_VOID_METADATA_TAGS: frozenset[str] = frozenset(
    {"base", "basefont", "bgsound", "link", "meta"}
)
_HEAD_CONTAINER_METADATA_TAGS: frozenset[str] = frozenset(
    {"noframes", "noscript", "script", "style", "template", "title"}
)
# WHATWG Infra §4.3 ASCII whitespace — the only whitespace ignored by HTML5
# tree construction in before-html, before-head, and in-head insertion modes.
_HTML_ASCII_WHITESPACE = "\t\n\f\r "


class SiteParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.ids: list[str] = []
        self.section_ids: set[str] = set()
        self.links: list[tuple[str, dict[str, str]]] = []
        self.purchase_forms: list[tuple[str, str]] = []
        self.purchase_skus: list[str] = []
        self.resources: list[str] = []
        self.inline_scripts = 0
        self.structured_data_blocks = 0
        self.inline_styles = 0
        self.inline_handlers: list[str] = []
        self.h1_count = 0
        self.main_open_count = 0
        self.main_close_count = 0
        self._main_depth = 0
        self.main_structure_errors: list[str] = []
        self._in_non_visible = 0
        self.images_without_alt = 0
        self.buttons_without_type = 0
        self.csp = ""
        self.csp_metas: list[str] = []
        self._head_state = "before_html"
        self._head_container_stack: list[str] = []
        self._head_saw_executable_or_resource = False
        self.head_malformed = False
        self.csp_outside_head = 0
        self.csp_after_resource = False
        self.duplicate_attributes: list[tuple[str, str]] = []
        self.html_lang = ""
        self.primary_actions: list[tuple[str, str]] = []
        self.conversions: list[str] = []
        self.canonical: list[str] = []
        self.hreflangs: list[tuple[str, str]] = []
        self.itemtypes: list[str] = []
        self.itemprops: list[str] = []
        self.evidence_filters: list[str] = []
        self.evidence_groups: list[str] = []
        self.text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        # WHATWG HTML5 §13.2.5.33: browsers retain the first attribute occurrence
        # and discard later duplicates, which are a parse error. Preserve first-wins
        # semantics and record duplicates so validation fails closed.
        values: dict[str, str] = {}
        for raw_name, raw_value in attrs:
            attr_name = raw_name.lower()
            if attr_name in values:
                self.duplicate_attributes.append((tag, attr_name))
                continue
            values[attr_name] = raw_value or ""
        if self._head_state == "before_html":
            if tag == "html":
                self._head_state = "before_head"
            else:
                # Non-<html> start tag before <html> violates explicit prelude (HTML5 §13.2.6.4.2).
                self.head_malformed = True
                self._head_state = "closed"
        elif self._head_state == "before_head":
            if tag == "head":
                self._head_state = "in_head"
            else:
                # Any element before <head> implicitly opens head/body (HTML5 §13.2.6.4.3).
                self.head_malformed = True
                self._head_state = "closed"
        elif self._head_state == "in_head":
            if tag == "head":
                self.head_malformed = True
            elif not self._head_container_stack:
                if tag in _HEAD_VOID_METADATA_TAGS:
                    pass
                elif tag in _HEAD_CONTAINER_METADATA_TAGS:
                    self._head_container_stack.append(tag)
                else:
                    # Any non-metadata start tag implicitly closes <head> per HTML5 §13.2.6.4.4.
                    self._head_state = "closed"
            elif tag not in _VOID_HTML_TAGS:
                self._head_container_stack.append(tag)
        elif tag == "head":
            self.head_malformed = True
        element_id = values.get("id")
        if element_id:
            self.ids.append(element_id)
            if tag == "section":
                self.section_ids.add(element_id)
        if tag == "html":
            self.html_lang = values.get("lang", "")
        if tag == "h1":
            self.h1_count += 1
        if tag == "main":
            self.main_open_count += 1
            if self._main_depth > 0:
                self.main_structure_errors.append("nested <main> landmark")
            self._main_depth += 1
        if tag in {"script", "style"}:
            self._in_non_visible += 1
        if tag == "a":
            self.links.append((values.get("href", ""), values))
            classes = set(values.get("class", "").split())
            if "btn-primary" in classes or "app-primary-action" in classes:
                conversion = values.get("data-conversion", "")
                self.primary_actions.append((values.get("href", ""), conversion))
        if tag == "form" and "purchase-form" in values.get("class", "").split():
            self.purchase_forms.append((values.get("action", ""), values.get("method", "").lower()))
        if tag == "input" and values.get("name") == "sku_id":
            self.purchase_skus.append(values.get("value", ""))
        if values.get("data-conversion"):
            self.conversions.append(values["data-conversion"])
        if values.get("itemtype"):
            self.itemtypes.append(values["itemtype"])
        if values.get("itemprop"):
            self.itemprops.extend(values["itemprop"].split())
        if values.get("data-evidence-filter"):
            self.evidence_filters.append(values["data-evidence-filter"])
        if "data-evidence-card" in values:
            self.evidence_groups.append(values.get("data-evidence-group", ""))
        if tag == "link" and values.get("rel") == "canonical":
            self.canonical.append(values.get("href", ""))
        if tag == "link" and values.get("rel") == "alternate" and values.get("hreflang"):
            self.hreflangs.append((values["hreflang"], values.get("href", "")))
        resource_link = tag == "link" and values.get("rel") in {
            "icon",
            "preload",
            "stylesheet",
        }
        if resource_link or tag in {"script", "img"}:
            resource = values.get("href") or values.get("src")
            if resource:
                self.resources.append(resource)
        # `application/ld+json` is a data block, not a script: the user agent
        # never executes it, so `script-src 'self'` neither blocks it nor is
        # weakened by it. Every other src-less <script> stays forbidden — the
        # rule exists to keep executable inline JavaScript off the site, and
        # this exemption is deliberately typed rather than general.
        if tag == "script" and not values.get("src"):
            if values.get("type", "").lower() == "application/ld+json":
                self.structured_data_blocks += 1
            else:
                self.inline_scripts += 1
        if tag == "style" or "style" in values:
            self.inline_styles += 1
        if tag == "img" and "alt" not in values:
            self.images_without_alt += 1
        if tag == "button" and not values.get("type"):
            self.buttons_without_type += 1
        for name in values:
            if name.startswith("on"):
                self.inline_handlers.append(name)
        is_ld_json = tag == "script" and values.get("type", "").lower() == "application/ld+json"
        if tag == "style" or (tag == "script" and not is_ld_json):
            self._head_saw_executable_or_resource = True
        if tag == "meta" and values.get("http-equiv", "").lower() == "content-security-policy":
            policy = values.get("content", "")
            in_effective_head = self._head_state == "in_head" and not self._head_container_stack
            if not in_effective_head:
                self.csp_outside_head += 1
            if self.resources or self._head_saw_executable_or_resource:
                self.csp_after_resource = True
            self.csp_metas.append(policy)
            if len(self.csp_metas) == 1:
                self.csp = policy

    def handle_endtag(self, tag: str) -> None:
        """Track closing landmark, effective HTML5 head state, and non-visible tags."""
        if tag == "main":
            self.main_close_count += 1
            if self._main_depth == 0:
                self.main_structure_errors.append("stray closing </main> before opening <main>")
            else:
                self._main_depth -= 1
        if tag in {"script", "style"} and self._in_non_visible > 0:
            self._in_non_visible -= 1
        if self._head_state in {"before_html", "before_head"}:
            # Any closing tag in the document prelude violates explicit structure
            # (HTML5 §13.2.6.4.2-3 reprocess head/body/html/br end tags into implicit trees).
            self.head_malformed = True
            self._head_state = "closed"
            self._head_container_stack.clear()
        elif self._head_state == "in_head":
            if tag == "head":
                self._head_state = "closed"
                self._head_container_stack.clear()
            elif tag in self._head_container_stack:
                while self._head_container_stack:
                    if self._head_container_stack.pop() == tag:
                        break
            elif not self._head_container_stack:
                # Unexpected closing tag directly inside <head> (e.g. </body>, </html>, </br>)
                # closes or corrupts the effective <head> per HTML5 §13.2.6.4.4.
                self.head_malformed = True
                self._head_state = "closed"

    def handle_pi(self, data: str) -> None:
        """Reject processing instructions inside the prelude or effective head."""
        del data
        if self._head_state in {"before_html", "before_head", "in_head"}:
            self.head_malformed = True
            self._head_state = "closed"

    def handle_data(self, data: str) -> None:
        if data.strip(_HTML_ASCII_WHITESPACE):
            if self._head_state in {"before_html", "before_head"}:
                # Any non-ASCII-whitespace character (including NBSP) implicitly opens <body>.
                self.head_malformed = True
                self._head_state = "closed"
            elif self._head_state == "in_head" and not self._head_container_stack:
                # Non-ASCII-whitespace directly inside <head> implicitly closes <head> per HTML5.
                self._head_state = "closed"
        stripped = data.strip()
        if stripped and self._in_non_visible == 0:
            self.text.append(stripped)


def local_target(site_root: Path, source: Path, href: str) -> Path | None:
    parsed = urlparse(href)
    if parsed.scheme or parsed.netloc or href.startswith("#"):
        return None
    path = unquote(parsed.path)
    if not path:
        return None
    target = site_root / path.lstrip("/") if path.startswith("/") else source.parent / path
    if path.endswith("/"):
        target /= "index.html"
    return target.resolve()


def public_path(site_root: Path, path: Path) -> str:
    relative = path.relative_to(site_root).as_posix()
    if relative == "index.html":
        return "/"
    if relative.endswith("/index.html"):
        return f"/{relative.removesuffix('index.html')}"
    return f"/{relative}"


_REQUIRED_CSP_MAP: dict[str, tuple[str, ...]] = {
    part.split()[0].lower(): tuple(part.split()[1:]) for part in REQUIRED_CSP
}
_VALUELESS_CSP_DIRECTIVES: frozenset[str] = frozenset(
    {"upgrade-insecure-requests", "block-all-mixed-content"}
)


def parse_csp_policy(raw: str) -> tuple[dict[str, tuple[str, ...]], list[str]]:
    """Parse a serialized CSP header per W3C CSP3 first-directive-wins rules.

    Parameters
    ----------
    raw
        Serialized ``Content-Security-Policy`` meta attribute value.

    Returns
    -------
    tuple[dict[str, tuple[str, ...]], list[str]]
        Mapping of effective lowercase directive names to value tokens, plus any
        malformed or duplicate-directive errors.
    """
    effective: dict[str, tuple[str, ...]] = {}
    issues: list[str] = []
    for raw_directive in raw.split(";"):
        stripped = raw_directive.strip()
        if not stripped:
            continue
        tokens = stripped.split()
        name = tokens[0].lower()
        values = tuple(tokens[1:])
        if not values and name not in _VALUELESS_CSP_DIRECTIVES:
            issues.append(f"CSP directive {name!r} has no value")
            continue
        if name in effective:
            issues.append(f"ambiguous duplicate CSP directive {name!r}")
            continue
        effective[name] = values
    return effective, issues


def validate_csp_declarations(relative: str, parser: SiteParser) -> list[str]:
    """Validate CSP meta-tag uniqueness, directive precedence, and required rules."""
    errors: list[str] = []
    if len(parser.csp_metas) == 0:
        return [f"{relative}: missing CSP declaration"]
    if len(parser.csp_metas) > 1:
        errors.append(
            f"{relative}: ambiguous multiple CSP meta declarations ({len(parser.csp_metas)})"
        )
    if parser.head_malformed:
        errors.append(f"{relative}: malformed document prelude or duplicate <head> declaration")
    if parser.csp_outside_head:
        errors.append(
            f"{relative}: CSP meta declaration must be a direct child of the effective <head>"
        )
    if parser.csp_after_resource:
        errors.append(f"{relative}: CSP meta declaration must precede protected head resources")
    effective, parse_issues = parse_csp_policy(parser.csp_metas[0])
    for issue in parse_issues:
        errors.append(f"{relative}: {issue}")
    for name, expected in sorted(_REQUIRED_CSP_MAP.items()):
        target_expected = (
            STATISTICS_CONNECT_SRC
            if name == "connect-src" and relative in STATISTICS_CONNECT_PAGES
            else expected
        )
        actual = effective.get(name)
        if actual != target_expected:
            errors.append(
                f"{relative}: missing or mismatched CSP directive {name} "
                f"(expected {' '.join(target_expected)!r}, found {actual!r})"
            )
    form_action = effective.get("form-action")
    if form_action is None or form_action.count("'self'") != 1:
        errors.append(f"{relative}: form-action must include 'self' exactly once")
    for name, values in effective.items():
        if "'unsafe-inline'" in values or "'unsafe-eval'" in values:
            errors.append(f"{relative}: CSP directive {name!r} contains an unsafe source")
    return errors


def validate_page_basics(relative: str, parser: SiteParser) -> list[str]:
    errors: list[str] = []
    if parser.duplicate_attributes:
        rendered = ", ".join(f"<{tag} {attr}>" for tag, attr in parser.duplicate_attributes)
        errors.append(f"{relative}: duplicate HTML attributes are forbidden: {rendered}")
    duplicates = sorted(name for name, count in Counter(parser.ids).items() if count > 1)
    if duplicates:
        errors.append(f"{relative}: duplicate ids: {', '.join(duplicates)}")
    if parser.images_without_alt:
        errors.append(f"{relative}: images without alt: {parser.images_without_alt}")
    if parser.buttons_without_type:
        errors.append(f"{relative}: buttons without explicit type: {parser.buttons_without_type}")
    for struct_err in parser.main_structure_errors:
        errors.append(f"{relative}: invalid <main> landmark structure: {struct_err}")
    if parser._main_depth != 0:
        errors.append(f"{relative}: unclosed <main> landmark (open depth={parser._main_depth})")
    if parser.main_open_count != 1 or parser.main_close_count != 1:
        errors.append(
            f"{relative}: expected one <main> landmark pair, "
            f"found open={parser.main_open_count} close={parser.main_close_count}"
        )
    if any("**" in chunk for chunk in parser.text):
        errors.append(f"{relative}: raw unrendered Markdown ** markers in visible text")
    if parser.inline_styles:
        errors.append(f"{relative}: inline styles are forbidden, found {parser.inline_styles}")
    if parser.inline_scripts:
        errors.append(f"{relative}: inline scripts are forbidden, found {parser.inline_scripts}")
    if parser.inline_handlers:
        errors.append(f"{relative}: inline event handlers are forbidden: {parser.inline_handlers}")
    errors.extend(validate_csp_declarations(relative, parser))
    return errors


def validate_strict_page(
    relative: str,
    parser: SiteParser,
    html: str,
    canonical: str,
    *,
    generated_marker: str | None = "generated-by: fluctara-public-catalogue-v2",
    enforce_hreflang: bool = True,
) -> list[str]:
    errors = validate_page_basics(relative, parser)
    if parser.html_lang != "en-GB":
        errors.append(f"{relative}: html lang must be en-GB, found {parser.html_lang!r}")
    if parser.h1_count != 1:
        errors.append(f"{relative}: expected one h1, found {parser.h1_count}")
    if parser.inline_scripts:
        errors.append(f"{relative}: inline scripts are forbidden, found {parser.inline_scripts}")
    if parser.structured_data_blocks > 1:
        errors.append(
            f"{relative}: expected one structured-data block, found {parser.structured_data_blocks}"
        )
    if parser.inline_styles:
        errors.append(f"{relative}: inline styles are forbidden, found {parser.inline_styles}")
    if parser.inline_handlers:
        errors.append(f"{relative}: inline event handlers are forbidden: {parser.inline_handlers}")
    if OWNER_PLACEHOLDER in html:
        errors.append(
            f"{relative}: published with an unresolved owner placeholder — a draft reached the site"
        )
    if parser.canonical != [canonical]:
        errors.append(f"{relative}: canonical must be exactly {canonical}")
    if enforce_hreflang:
        expected_hreflangs = {("en-GB", canonical), ("x-default", canonical)}
        if set(parser.hreflangs) != expected_hreflangs or len(parser.hreflangs) != 2:
            errors.append(f"{relative}: en-GB and x-default hreflang must match canonical")
    if generated_marker and generated_marker not in html:
        errors.append(f"{relative}: generated page marker is missing")
    if len(" ".join(parser.text)) < 160:
        errors.append(f"{relative}: no-JS page content is unexpectedly sparse")
    return errors


def validate_evidence_page(site_root: Path, path: Path, parser: SiteParser, html: str) -> list[str]:
    relative = path.relative_to(site_root).as_posix()
    canonical = f"https://fluctara.com{public_path(site_root, path)}"
    errors = validate_strict_page(
        relative,
        parser,
        html,
        canonical,
        generated_marker="generated-by: fluctara-public-evidence-v1",
    )
    itemtypes = Counter(parser.itemtypes)
    if itemtypes["https://schema.org/BreadcrumbList"] != 1:
        errors.append(f"{relative}: expected one BreadcrumbList")
    prohibited = {
        "https://schema.org/AggregateRating",
        "https://schema.org/ClaimReview",
        "https://schema.org/Offer",
        "https://schema.org/Product",
        "https://schema.org/Review",
    }
    found_prohibited = sorted(prohibited & set(itemtypes))
    if found_prohibited:
        errors.append(
            f"{relative}: commerce or review structured data is forbidden: {found_prohibited}"
        )
    lowered = html.lower()
    for private_value in ("subject:", "docs/internal", "/home/", "/media/"):
        if private_value in lowered:
            errors.append(f"{relative}: private locator leaked: {private_value}")
    if "not inferred" not in lowered or not re.search(
        r"(?:does not prove|proof) that fluctara caused", lowered
    ):
        errors.append(f"{relative}: causal non-inference boundary is missing")

    is_index = relative == "evidence/index.html"
    if is_index:
        if parser.evidence_groups:
            filters = parser.evidence_filters
            if filters.count("all") != 1 or len(filters) != len(set(filters)):
                errors.append(
                    f"{relative}: evidence filters must be unique with exactly one all filter"
                )
            if set(filters) - {"all"} != set(parser.evidence_groups):
                errors.append(f"{relative}: evidence filter and card groups differ")
            if "evidence-filter-status" not in parser.ids:
                errors.append(f"{relative}: accessible filter status is missing")
        elif parser.evidence_filters:
            errors.append(f"{relative}: evidence filters exist without evidence cards")
    else:
        required_copy = {
            "evidence context",
            "evidence type",
            "evidence level",
            "population or setup",
            "result",
            "uncertainty",
            "limitations",
            "evidence references",
            "correction history",
            "related programme",
            "source state",
            "publication custody",
            "causal conclusion",
        }
        text = " ".join(parser.text).lower()
        missing_copy = sorted(value for value in required_copy if value not in text)
        if missing_copy:
            errors.append(f"{relative}: required evidence facts missing: {', '.join(missing_copy)}")
        if parser.evidence_filters or parser.evidence_groups:
            errors.append(
                f"{relative}: index filter controls are forbidden on evidence detail pages"
            )
    return errors


def validate_reliability_page(
    site_root: Path, path: Path, parser: SiteParser, html: str
) -> list[str]:
    """Validate the public ledger's disclosure, freshness, and custody boundary."""

    relative = path.relative_to(site_root).as_posix()
    canonical = f"https://fluctara.com{public_path(site_root, path)}"
    errors = validate_strict_page(
        relative,
        parser,
        html,
        canonical,
        generated_marker="generated-by: fluctara-public-reliability-v1",
    )
    itemtypes = Counter(parser.itemtypes)
    if itemtypes["https://schema.org/BreadcrumbList"] != 1:
        errors.append(f"{relative}: expected one BreadcrumbList")
    prohibited = {
        "https://schema.org/AggregateRating",
        "https://schema.org/ClaimReview",
        "https://schema.org/Offer",
        "https://schema.org/Product",
        "https://schema.org/Review",
    }
    found_prohibited = sorted(prohibited & set(itemtypes))
    if found_prohibited:
        errors.append(f"{relative}: commerce or review data is forbidden: {found_prohibited}")
    lowered = " ".join(parser.text).lower()
    required_copy = {
        "reviewed, delayed, and redacted",
        "known public impact without exploit detail",
        "every prior public revision remains visible",
        "overdue status checks display an explicit warning",
        "aggregate, redacted, non-exploit",
        "silence or delay is not proof",
    }
    missing_copy = sorted(value for value in required_copy if value not in lowered)
    if missing_copy:
        errors.append(f"{relative}: reliability boundary missing: {', '.join(missing_copy)}")
    for private_value in ("subject:", "docs/internal", "/home/", "/media/"):
        if private_value in html.lower():
            errors.append(f"{relative}: private locator leaked: {private_value}")
    return errors


def validate_catalogue_page(
    site_root: Path, path: Path, parser: SiteParser, html: str
) -> list[str]:
    relative = path.relative_to(site_root).as_posix()
    canonical = f"https://fluctara.com{public_path(site_root, path)}"
    errors = validate_strict_page(relative, parser, html, canonical)
    itemtypes = Counter(parser.itemtypes)
    if itemtypes["https://schema.org/BreadcrumbList"] != 1:
        errors.append(f"{relative}: expected one BreadcrumbList")
    prohibited = {
        "https://schema.org/AggregateRating",
        "https://schema.org/Review",
    }
    found_prohibited = sorted(prohibited & set(itemtypes))
    if found_prohibited:
        errors.append(f"{relative}: fake review structured data is forbidden: {found_prohibited}")
    is_build_offer = OFFER_PAGE_MARKER in html
    is_programme_detail = (
        relative.startswith("programmes/")
        and relative != "programmes/index.html"
        and not is_build_offer
    )
    declared_states = [name for name, marker in OFFER_STATE_MARKERS.items() if marker in html]
    offer_state = declared_states[0] if len(declared_states) == 1 else None
    if is_build_offer:
        if itemtypes["https://schema.org/Product"]:
            errors.append(f"{relative}: a build offer must not publish a Product")
        if len(declared_states) != 1:
            errors.append(f"{relative}: a build offer must declare exactly one sale state")
        has_control = bool(
            itemtypes["https://schema.org/Offer"] or parser.conversions.count("purchase-programme")
        )
        if offer_state == "preview" and has_control:
            errors.append(
                f"{relative}: a build offer not on sale must not carry a purchase control"
            )
        if offer_state == "on_sale" and not has_control:
            errors.append(f"{relative}: a build offer on sale must carry its purchase control")
        if offer_state == "on_sale" and "Nothing is on sale yet" in html:
            errors.append(f"{relative}: a build offer on sale still says nothing is on sale")
        for needle, label in (
            ("What this is", "statement of what the programme is and is not"),
            ("phase-table", "phase plan"),
            ("not what plays for the whole length", "note that the headline is the main phase"),
        ):
            if needle not in html:
                errors.append(f"{relative}: build offer is missing its {label}")
    offer_count = itemtypes["https://schema.org/Offer"]
    purchase_count = parser.conversions.count("purchase-programme")
    maximum_purchase_count = 2 if is_build_offer else 1
    if offer_count != purchase_count or offer_count > maximum_purchase_count:
        errors.append(f"{relative}: Offer and purchase CTA must be a one-to-one approved pair")
    if is_build_offer and offer_state == "on_sale" and purchase_count != 2:
        errors.append(f"{relative}: an on-sale build offer needs audio and audiovisual controls")
    if is_build_offer and offer_state == "on_sale":
        slug = relative.removeprefix("programmes/").removesuffix("/index.html")
        if parser.purchase_skus != [f"{slug}-audio", f"{slug}-audiovisual"]:
            errors.append(f"{relative}: purchase controls do not bind the exact two variant SKUs")
    expected_purchase_forms = [
        ("https://api.fluctara.com/api/v1/public-purchases/checkout", "post")
    ] * purchase_count
    if parser.purchase_forms != expected_purchase_forms:
        errors.append(f"{relative}: every purchase form must POST to the exact public API endpoint")
    page_csp_directives = {
        directive.strip() for directive in parser.csp.split(";") if directive.strip()
    }
    if (
        purchase_count
        and "form-action 'self' https://api.fluctara.com https://polar.sh"
        not in page_csp_directives
    ):
        errors.append(
            f"{relative}: CSP must authorise the exact public API form origin "
            "and the provider checkout origin it redirects to"
        )
    if is_programme_detail:
        if itemtypes["https://schema.org/Product"] != 1:
            errors.append(f"{relative}: expected one Product")
        required_props = {"sku", "name", "description"}
        missing_props = sorted(required_props - set(parser.itemprops))
        if missing_props:
            errors.append(f"{relative}: Product properties missing: {', '.join(missing_props)}")
        required_copy = {
            "exact programme details",
            "duration",
            "evidence status",
            "optional app status",
            "published formats",
            "safety",
            "accessibility",
            "questions",
            "contact support",
        }
        text = " ".join(parser.text).lower()
        missing_copy = sorted(value for value in required_copy if value not in text)
        if missing_copy:
            errors.append(
                f"{relative}: required programme facts missing: {', '.join(missing_copy)}"
            )
    elif itemtypes["https://schema.org/Product"] or (
        (offer_count or purchase_count) and not (is_build_offer and offer_state == "on_sale")
    ):
        errors.append(
            f"{relative}: product commerce data is forbidden outside programme detail pages"
        )
    return errors


def validate_landing(
    parser: SiteParser,
    html: str,
    css: str,
    landing_css: str,
    boot_js: str,
    js: str,
) -> list[str]:
    errors = validate_strict_page(
        "index.html",
        parser,
        html,
        "https://fluctara.com/",
        generated_marker=None,
    )
    missing_sections = sorted(REQUIRED_SECTIONS - parser.section_ids)
    if missing_sections:
        errors.append(f"index.html: missing landing sections: {', '.join(missing_sections)}")
    missing_legacy = sorted(LEGACY_IDS - set(parser.ids))
    if missing_legacy:
        errors.append(f"index.html: missing legacy ids: {', '.join(missing_legacy)}")
    first_primary = parser.primary_actions[0] if parser.primary_actions else None
    if first_primary != ("https://app.fluctara.com/session", "open-app"):
        errors.append("index.html: first primary CTA must open the Fluctara app")
    app_primary_actions = [
        (href, conversion)
        for href, conversion in parser.primary_actions
        if conversion == "open-app"
    ]
    if not app_primary_actions or any(
        href != "https://app.fluctara.com/session" for href, _ in app_primary_actions
    ):
        errors.append("index.html: app primary CTAs must target the exact session surface")

    catalogue_primary_actions = [
        (href, conversion)
        for href, conversion in parser.primary_actions
        if conversion != "open-app"
    ]
    catalogue_conversions = {conversion for _, conversion in catalogue_primary_actions}
    direct_primary = bool(catalogue_primary_actions) and catalogue_conversions == {
        "explore-programmes"
    }
    availability_primary = (
        bool(catalogue_primary_actions)
        and catalogue_conversions == {"programme-updates"}
        and all(
            href.startswith("mailto:protoscience@anulum.li?")
            for href, _ in catalogue_primary_actions
        )
        and "first release in preparation" in " ".join(parser.text).lower()
        and "purchase-programme" not in parser.conversions
        and "https://schema.org/Offer" not in parser.itemtypes
    )
    if not direct_primary and not availability_primary:
        errors.append(
            "index.html: supplementary catalogue CTAs must explore approved programmes "
            "or use the fail-closed first-release availability path"
        )
    html_lower = html.lower()
    if "the main product" not in html_lower or "supplementary access" not in html_lower:
        errors.append("index.html: app-first product hierarchy is missing")
    if "optional app" in html_lower or "app remains optional" in html_lower:
        errors.append("index.html: superseded optional-app hierarchy remains")
    if 'href="css/landing.css"' not in html:
        errors.append("index.html: dedicated landing stylesheet is missing")
    # The sinusoidal field moved out of the welcome gate and behind the whole
    # document, so it is the shared `site-canvas` now; either satisfies the
    # identity this checks for, and one of them must be present.
    has_field = 'id="hero-canvas"' in html or 'id="site-canvas"' in html
    if not has_field or 'id="demo-canvas"' not in html:
        errors.append("index.html: sinusoidal visual identity is incomplete")
    if not re.search(r'<canvas\s+id="demo-canvas"\s+role="img"\s+aria-label="[^"]+"', html):
        errors.append("index.html: oscillator canvas image semantics are incomplete")
    release_anchor = html.find('id="release-standard"')
    release_content = html.find('class="prebuilt-standard')
    feature_end = html.find("<!-- catalogue-feature:end -->")
    if (
        release_anchor < 0
        or release_content < 0
        or release_anchor > release_content
        or release_anchor < feature_end
    ):
        errors.append("index.html: release-standard anchor must identify the standard strip")
    if "--accent-purple" in css or "--accent-purple" in landing_css:
        errors.append("landing styles: stale colour-specific accent token remains")
    if "--accent-secondary" not in css:
        errors.append("site styles: semantic secondary accent token is missing")
    # One palette, defined once. The landing stylesheet used to carry a second
    # complete set of these tokens, which is why the landing page and every
    # other page had different grounds, text colours and accents while both
    # looked deliberate. The landing keeps only its own `--landing-*` tokens.
    stray_palette = sorted(
        token
        for token in re.findall(r"--[a-z0-9-]+(?=:\s*(?:#|rgba?\())", landing_css)
        if not token.startswith("--landing-")
    )
    if stray_palette:
        errors.append(
            "landing styles: palette tokens must live in main.css only; "
            f"landing.css still defines {sorted(set(stray_palette))}"
        )
    for phrase in sorted(STALE_OR_UNSAFE_COPY):
        if phrase in html_lower:
            errors.append(f"index.html: stale or unsafe copy remains: {phrase}")
    if "not a medical device" not in html_lower:
        errors.append("index.html: non-medical boundary is missing")
    if "not eeg input" not in html_lower or "not evidence of a personal outcome" not in html_lower:
        errors.append("index.html: illustrative demo boundary is incomplete")
    if "neither lane automatically becomes an available product" not in html_lower:
        errors.append("index.html: experimental conversion boundary is missing")
    if not re.search(r"^\.fade-in\s*\{[^}]*opacity:\s*1", css, re.MULTILINE | re.DOTALL):
        errors.append("fade-in content is not visible by default")
    if ".js-motion .fade-in" not in css:
        errors.append("progressive motion scope is missing")
    if "prefers-reduced-motion: reduce" not in css:
        errors.append("reduced-motion stylesheet is missing")
    if ":focus-visible" not in css or "min-height: 44px" not in css:
        errors.append("shared focus or 44px target rules are missing")
    if "target.focus({ preventScroll: true })" not in js:
        errors.append("skip-link focus transfer is missing")
    if "navMenu.inert" not in js:
        errors.append("closed mobile navigation is not removed from focus order")
    network_primitives = ("fetch(", "sendBeacon", "XMLHttpRequest", "WebSocket")
    if any(primitive in boot_js or primitive in js for primitive in network_primitives):
        errors.append("landing JavaScript contains a network telemetry primitive")
    if "classList.remove('no-js')" not in boot_js or "classList.add('js-enabled')" not in boot_js:
        errors.append("pre-paint no-JS boot contract is missing")
    boot_position = html.find('src="js/boot.js"')
    style_position = html.find('rel="stylesheet"')
    if boot_position < 0 or style_position < 0 or boot_position > style_position:
        errors.append("pre-paint boot script must load before the landing stylesheet")
    if "fluctara:conversion" not in js or "data-conversion" not in html:
        errors.append("consent-safe conversion event seam is missing")
    return errors


def validate_accessibility_statement(parser: SiteParser, html: str) -> list[str]:
    """Validate the accessibility statement's structure and claim boundaries.

    Parameters
    ----------
    parser:
        Parsed statement document.
    html:
        Raw statement HTML used by the shared strict-page checks.

    Returns
    -------
    list[str]
        Validation errors; an empty list indicates that every bounded check
        passed.
    """
    errors = validate_strict_page(
        "accessibility.html",
        parser,
        html,
        "https://fluctara.com/accessibility.html",
        generated_marker=None,
    )
    text = " ".join(parser.text).lower()
    required_copy = {
        "accessibility statement",
        "not a certification",
        "known gaps",
        "keyboard",
        "screen reader",
        "reduced motion",
        "immediate stop",
        "contact",
    }
    missing = sorted(required_copy - {phrase for phrase in required_copy if phrase in text})
    if missing:
        errors.append(f"accessibility.html: required statement facts missing: {', '.join(missing)}")
    if "main-content" not in parser.ids:
        errors.append("accessibility.html: main landmark target is missing")
    return errors


def validate_topic_page(site_root: Path, path: Path, parser: SiteParser, html: str) -> list[str]:
    """Hold a topic page to the strict page contract plus its own two duties."""

    relative = path.relative_to(site_root).as_posix()
    canonical = f"https://fluctara.com{public_path(site_root, path)}"
    errors = validate_strict_page(
        relative,
        parser,
        html,
        canonical,
        generated_marker="generated-by: fluctara-public-topic-v1",
    )
    if Counter(parser.itemtypes)["https://schema.org/BreadcrumbList"] != 1:
        errors.append(f"{relative}: expected one BreadcrumbList")
    # The two properties a topic page exists to carry. A page that states no
    # limit, or that ends the journey, is a regression this site must not ship.
    if 'class="topic-boundary"' not in html or "does not claim" not in html.lower():
        errors.append(f"{relative}: the stated-limits section is missing")
    if 'class="topic-related"' not in html:
        errors.append(f"{relative}: the page must link onward")
    lowered = html.lower()
    for phrase in sorted(STALE_OR_UNSAFE_COPY):
        if phrase in lowered:
            errors.append(f"{relative}: stale or unsafe copy remains: {phrase}")
    if relative == "statistics/index.html":
        visible_text = " ".join(parser.text)
        visible_lower = visible_text.lower()
        if "Statistics unavailable" not in visible_text:
            errors.append(f"{relative}: no-JS Statistics unavailable fallback is missing")
        required_ids = {
            "public-statistics-card",
            "public-statistics-status",
            "public-statistics-users",
            "public-statistics-date",
        }
        missing_ids = sorted(required_ids - set(parser.ids))
        if missing_ids:
            errors.append(f"{relative}: statistics readout ids missing: {', '.join(missing_ids)}")
        if "../js/statistics.js" not in parser.resources:
            errors.append(f"{relative}: deferred statistics.js script is missing")
        for required_phrase in (
            "registered accounts",
            "excluding team accounts",
            "no marketing claim",
        ):
            if required_phrase not in visible_lower:
                errors.append(f"{relative}: required statistics wording missing: {required_phrase}")
    return errors


def validate_explore_page(site_root: Path, path: Path, parser: SiteParser, html: str) -> list[str]:
    """Hold ``/explore/`` to strict page, boundary, onward-link, and live-count freshness rules."""

    relative = path.relative_to(site_root).as_posix()
    canonical = f"https://fluctara.com{public_path(site_root, path)}"
    errors = validate_strict_page(
        relative,
        parser,
        html,
        canonical,
        generated_marker="generated-by: fluctara-public-explore-v1",
    )
    if Counter(parser.itemtypes)["https://schema.org/BreadcrumbList"] != 1:
        errors.append(f"{relative}: expected one BreadcrumbList")
    if 'class="topic-boundary"' not in html or "does not claim" not in html.lower():
        errors.append(f"{relative}: the stated-limits section is missing")
    if 'class="topic-related"' not in html:
        errors.append(f"{relative}: the page must link onward")
    lowered = html.lower()
    for phrase in sorted(STALE_OR_UNSAFE_COPY):
        if phrase in lowered:
            errors.append(f"{relative}: stale or unsafe copy remains: {phrase}")
    repo_root = str(Path(__file__).resolve().parents[1])
    if repo_root not in sys.path:
        sys.path.insert(0, repo_root)
    from tools.public_explore_site import check as check_explore_site

    errors.extend(check_explore_site(site_root))
    return errors


def pages_missing_from_footer(sitemap: str, footer: str) -> list[str]:
    """Return the published routes that the footer neither links nor covers by a parent page."""
    linked = {
        "/" + href.lstrip("/")
        for href in re.findall(r'href="([^"]+)"', footer)
        if not urlparse(href).scheme
    }
    parents = tuple(route for route in linked if route.endswith("/"))
    routes = [urlparse(loc).path for loc in re.findall(r"<loc>([^<]+)</loc>", sitemap)]
    return [
        route
        for route in routes
        if route != "/" and route not in linked and not route.startswith(parents)
    ]


def validate(site_root: Path) -> list[str]:
    # Parsed pages and their link targets use resolved paths, including when
    # the caller supplies the public directory relative to the checkout.
    site_root = site_root.resolve()
    errors: list[str] = []
    index = site_root / "index.html"
    css_path = site_root / "css/main.css"
    landing_css_path = site_root / "css/landing.css"
    boot_js_path = site_root / "js/boot.js"
    js_path = site_root / "js/main.js"
    statistics_js_path = site_root / "js/statistics.js"
    required_routes = (
        site_root / "accessibility.html",
        site_root / "explore/index.html",
        site_root / "programmes/index.html",
        site_root / "collections/index.html",
        site_root / "evidence/index.html",
        site_root / "reliability/index.html",
        site_root / "sensory/index.html",
        site_root / "sensory/devices/index.html",
        *(site_root / path for path in sorted(DEVICE_REFERENCE_PAGES)),
        *(site_root / slug / "index.html" for slug in sorted(TOPIC_SLUGS)),
    )
    for path in (
        index,
        css_path,
        landing_css_path,
        boot_js_path,
        js_path,
        statistics_js_path,
        *required_routes,
    ):
        if not path.is_file():
            errors.append(f"missing required file: {path}")
    if errors:
        return errors

    css = css_path.read_text(encoding="utf-8")
    landing_css = landing_css_path.read_text(encoding="utf-8")
    boot_js = boot_js_path.read_text(encoding="utf-8")
    js = js_path.read_text(encoding="utf-8")
    html_paths = sorted(
        path for path in site_root.rglob("*.html") if not path.name.startswith("google")
    )
    parsed_pages: dict[Path, SiteParser] = {}
    page_html: dict[Path, str] = {}
    for path in html_paths:
        html = path.read_text(encoding="utf-8")
        parser = SiteParser()
        parser.feed(html)
        resolved = path.resolve()
        parsed_pages[resolved] = parser
        page_html[resolved] = html
        relative = path.relative_to(site_root).as_posix()
        if relative == "index.html":
            errors.extend(validate_landing(parser, html, css, landing_css, boot_js, js))
        elif relative == "accessibility.html":
            errors.extend(validate_accessibility_statement(parser, html))
        elif relative.startswith("sensory/devices/"):
            if relative not in SENSORY_INVENTORY_PAGES | DEVICE_REFERENCE_PAGES:
                errors.append(f"{relative}: unexpected inventory page")
            errors.extend(
                validate_strict_page(
                    relative,
                    parser,
                    html,
                    f"https://fluctara.com{public_path(site_root, path)}",
                    generated_marker="generated-by: fluctara-sensory-devices-v1",
                )
            )
            if len(html.encode("utf-8")) > 45_000:
                errors.append(f"{relative}: exceeds inventory HTML byte budget")
            if Counter(parser.itemtypes)["https://schema.org/BreadcrumbList"] != 1:
                errors.append(f"{relative}: expected one BreadcrumbList")
        elif relative == "explore/index.html":
            errors.extend(validate_explore_page(site_root, path, parser, html))
        elif relative.startswith(("programmes/", "collections/")):
            errors.extend(validate_catalogue_page(site_root, path, parser, html))
        elif relative.startswith("evidence/"):
            errors.extend(validate_evidence_page(site_root, path, parser, html))
        elif relative.startswith("reliability/"):
            errors.extend(validate_reliability_page(site_root, path, parser, html))
        elif relative.split("/")[0] in TOPIC_SLUGS:
            errors.extend(validate_topic_page(site_root, path, parser, html))
        else:
            errors.extend(validate_page_basics(relative, parser))

    views = view_patterns(site_root)
    incoming: Counter[Path] = Counter()
    for source, parser in parsed_pages.items():
        relative = source.relative_to(site_root).as_posix()
        for href, attrs in parser.links:
            if not href:
                errors.append(f"{relative}: empty link href")
                continue
            parsed = urlparse(href)
            if parsed.scheme in {"http", "https"}:
                allowed_hosts = (
                    ALLOWED_EXTERNAL_HOSTS | SENSORY_MANUFACTURER_HOSTS
                    if relative in SENSORY_INVENTORY_PAGES
                    else ALLOWED_EXTERNAL_HOSTS
                )
                atlas_reference = (
                    relative.startswith("human-holonomic-atlas/") and href in ATLAS_REFERENCES
                )
                device_reference = relative in DEVICE_REFERENCE_PAGES and href in DEVICE_REFERENCES
                if (
                    parsed.hostname not in allowed_hosts
                    and not atlas_reference
                    and not device_reference
                ):
                    errors.append(f"{relative}: unapproved external link host: {parsed.hostname}")
                elif (
                    relative in SENSORY_INVENTORY_PAGES
                    and parsed.hostname in SENSORY_MANUFACTURER_HOSTS
                ):
                    if parsed.hostname == "github.com" and href not in {
                        "https://github.com/neuroidss/FreeEEG32-beta",
                        "https://github.com/neuroidss/FreeEEG128-alpha",
                        "https://github.com/oymotion/SynchroniSDKPython",
                    }:
                        errors.append(f"{relative}: unapproved hardware project URL: {href}")
                    if parsed.scheme != "https":
                        errors.append(f"{relative}: manufacturer link must use https: {href}")
                    if parsed.query:
                        errors.append(
                            f"{relative}: manufacturer link must not carry query parameters: {href}"
                        )
                opens_new_tab = attrs.get("target") == "_blank"
                if opens_new_tab and "noopener" not in attrs.get("rel", "").split():
                    errors.append(f"{relative}: target=_blank missing rel=noopener: {href}")
            elif parsed.scheme not in {"", "mailto"}:
                errors.append(f"{relative}: unapproved link scheme: {parsed.scheme}")
            target = local_target(site_root, source, href)
            if href.startswith("#"):
                target = source
            if target is None:
                continue
            if not target.is_relative_to(site_root):
                errors.append(f"{relative}: local link escapes site root: {href}")
                continue
            if not target.is_file():
                errors.append(f"{relative}: missing local link target: {href}")
                continue
            incoming[target] += 1
            if parsed.fragment:
                target_parser = parsed_pages.get(target)
                if target_parser is not None and not has_fragment(
                    parsed.fragment, target_parser.ids, views.get(target)
                ):
                    errors.append(f"{relative}: broken fragment link: {href}")

        for resource in parser.resources:
            parsed = urlparse(resource)
            if parsed.scheme in {"http", "https"} or parsed.netloc:
                errors.append(f"{relative}: external page resource is forbidden: {resource}")
                continue
            target = local_target(site_root, source, resource)
            if target is not None and (
                not target.is_relative_to(site_root) or not target.is_file()
            ):
                errors.append(f"{relative}: missing or escaping local resource: {resource}")

    for route in required_routes:
        if incoming[route.resolve()] == 0:
            errors.append(f"orphan public route: {route.relative_to(site_root)}")
    for path in html_paths:
        relative = path.relative_to(site_root).as_posix()
        if (
            relative.startswith("evidence/")
            and relative != "evidence/index.html"
            and incoming[path.resolve()] == 0
        ):
            errors.append(f"orphan public evidence record: {relative}")
    # One navigation, everywhere. The catalogue pages once labelled the
    # application "Optional App" while the evidence pages said "Open App",
    # because two generators each kept their own copy of this markup. Comparing
    # the rendered block across every page catches that class of divergence no
    # matter which generator, or which hand-authored page, drifts.
    navigations: dict[str, list[str]] = {}
    for source in parsed_pages:
        relative = source.relative_to(site_root).as_posix()
        if relative in STANDALONE_DOCUMENTS:
            continue
        block = re.search(
            r'<ul class="nav-links" id="primary-navigation">(.*?)</ul>',
            page_html[source],
            re.DOTALL,
        )
        if block is None:
            errors.append(f"{relative}: primary navigation is missing")
            continue
        # `aria-current` legitimately differs: it marks the page you are on.
        # Everything else about the block must be byte-identical.
        normalised = " ".join(block.group(1).replace(' aria-current="page"', "").split())
        navigations.setdefault(normalised, []).append(relative)
    if len(navigations) > 1:
        variants = sorted(sorted(pages)[0] for pages in navigations.values())
        errors.append(f"primary navigation differs between pages: {', '.join(variants)}")

    # The footer carries the complete site map, so a page with a stale one is a
    # page a crawler reaches less of. Relative depth is the only difference a
    # correct footer may have, so it is normalised away before comparing.
    footers: dict[str, list[str]] = {}
    for source in parsed_pages:
        relative = source.relative_to(site_root).as_posix()
        if relative in STANDALONE_DOCUMENTS:
            continue
        block = re.search(
            r'<div class="footer-grid.*?(?=<div class="footer-bottom")',
            page_html[source],
            re.DOTALL,
        )
        if block is None:
            errors.append(f"{relative}: footer site map is missing")
            continue
        normalised = " ".join(block.group(0).replace("../", "").split())
        footers.setdefault(normalised, []).append(relative)
    if len(footers) > 1:
        variants = sorted(sorted(pages)[0] for pages in footers.values())
        errors.append(f"footer site map differs between pages: {', '.join(variants)}")
    sitemap = (site_root / "sitemap.xml").read_text(encoding="utf-8")
    errors.extend(
        f"footer site map has no link to {route}"
        for route in pages_missing_from_footer(sitemap, " ".join(footers))
    )

    for relative, budget in BYTE_BUDGETS.items():
        size = (site_root / relative).stat().st_size
        if size > budget:
            errors.append(f"byte budget exceeded: {relative} is {size}, limit {budget}")
    for path in html_paths:
        size = path.stat().st_size
        if size > 45_000:
            errors.append(f"HTML byte budget exceeded: {path.relative_to(site_root)} is {size}")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", type=Path, default=Path("docs/site"))
    args = parser.parse_args()
    site_root = args.site.resolve()
    errors = validate(site_root)
    if errors:
        for error in errors:
            print(f"FAIL: {error}", file=sys.stderr)
        return 1
    print("public-site-gate: PASS")
    for relative, budget in BYTE_BUDGETS.items():
        size = (site_root / relative).stat().st_size
        print(f"  {relative}: {size}/{budget} bytes")
    print(f"  landing sections: {len(REQUIRED_SECTIONS)}")
    print(f"  legacy ids: {len(LEGACY_IDS)}")
    print(f"  topic pages: {len(TOPIC_SLUGS)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
