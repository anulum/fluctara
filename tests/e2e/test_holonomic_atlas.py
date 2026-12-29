# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Human Holonomic Atlas browser checks
"""Verify public navigation, study bounds, and numerical behaviour."""

from __future__ import annotations

import cmath
import itertools
import json
from typing import TYPE_CHECKING

import pytest
from scripts.atlas_sections import MODELS, decode, read_pack
from scripts.build_sensory_atlas import SITE, whole_body

from tests.e2e.test_public_site_layout import public_page as public_page
from tests.e2e.test_public_site_layout import public_site_url as public_site_url
from tests.unit.sensory_contracts import contract

if TYPE_CHECKING:
    from pathlib import Path

    from playwright.sync_api import Locator, Page


def _follow(page: Page, link: Locator, target: str) -> None:
    """Follow a link and wait until the scripts of the page behind it have run."""
    link.click()
    page.wait_for_url(f"**/human-holonomic-atlas/{target}")


def _open_viewer(page: Page, link: str) -> None:
    """Follow a link and wait until the viewer's script accepts a file."""
    page.get_by_role("link", name=link).click()
    page.locator("#file:enabled").wait_for(state="attached")


def _repeat_field(page: Page, payload: str, key: str, selector: str = "#file") -> None:
    """Prepend an escaped duplicate that native JSON parsing would silently drop."""
    token = f'"{key}":'
    assert token in payload
    encoded = payload.replace(token, f'"\\u{ord(key[0]):04x}{key[1:]}":null, {token}', 1)
    assert json.loads(encoded) == json.loads(payload)
    page.set_input_files(
        selector,
        {"name": "duplicate.json", "mimeType": "application/json", "buffer": encoded.encode()},
    )


def test_holonomic_atlas(public_page: Page, public_site_url: str) -> None:
    """Keep animal measurements separate from the real human conductivity fit."""
    page = public_page
    page.goto(public_site_url + "/")
    _follow(page, page.locator("#human-holonomic-atlas a"), "")
    assert page.url == public_site_url + "/human-holonomic-atlas/"
    assert page.locator("#mtValues tr").count() == 5
    for exponent in (2, 4, 6):
        page.locator("#hzHuman").fill(str(exponent))
        for i, (dc, limit, tau, alpha) in enumerate(
            [(0.107, 0.711, 0.901, 0.198), (0.513, 0.808, 3.099, 0.318), (0.194, 0.209, 38.367, 0)]
        ):
            z = 2j * cmath.pi * 10**exponent * tau * 1e-6
            expected = (limit + (dc - limit) / (1 + z ** (1 - alpha))).real
            value = page.locator("#humanResults strong").nth(i).inner_text()
            assert abs(float(value.split()[0]) - expected) <= 0.000051
    muscle = page.locator("#muscleMap")
    page.wait_for_function("document.querySelector('#sliceInfo').textContent.includes('2050')")
    probe = page.locator("#voxel")
    assert "Right flexor digitorum profundus" in probe.inner_text()
    assert "uZ²" in probe.inner_text()
    before = muscle.evaluate("el => el.toDataURL()")
    page.locator("#orientation").select_option(index=1)
    assert muscle.evaluate("el => el.toDataURL()") != before
    assert "uZ²" not in probe.inner_text()
    muscle.press("ArrowRight")
    assert "grid 40, 39" in probe.inner_text()
    page.locator("#armSide").select_option(index=1)
    assert "Left forearm" in page.locator("#sliceInfo").inner_text()
    for index, z in enumerate((1870, 1960, 2050, 2140, 2230)):
        page.locator("#armLevel").select_option(index=index)
        assert f"Z index {z}" in page.locator("#sliceInfo").inner_text()
    muscle.click(position={"x": 5, "y": 5})
    assert "no estimate" in probe.inner_text()
    page.locator("#mtProperty").select_option(index=1)
    page.locator("#mtTissue").select_option(index=1)
    assert page.locator("#mtMeasured").inner_text() == "0.91 S/m"
    page.set_viewport_size({"width": 360, "height": 800})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.goto(public_site_url + "/sensory/")
    _follow(page, page.locator("main").get_by_role("link", name="Human Holonomic Atlas"), "")
    assert page.locator("#hzHuman").is_visible()


@pytest.mark.parametrize("name", ["motion", "interior", "validation", "cohort", "review"])
def test_a_viewer_is_marked_in_the_menu(public_page: Page, public_site_url: str, name: str) -> None:
    """The menu of a viewer marks the open page with the words of its heading."""
    page = public_page
    page.goto(f"{public_site_url}/human-holonomic-atlas/{name}.html")
    menu = page.get_by_role("navigation", name="Human Holonomic Atlas")
    current = menu.locator("[aria-current=page]")
    assert current.get_attribute("href") == f"./{name}.html"
    assert current.inner_text() == page.locator("h1").inner_text()


@pytest.mark.parametrize("name", ["motion", "interior", "validation", "cohort"])
def test_a_viewer_keeps_space_around_its_text(
    public_page: Page, public_site_url: str, name: str
) -> None:
    """No paragraph touches the controls below it."""
    page = public_page
    page.goto(f"{public_site_url}/human-holonomic-atlas/{name}.html")
    gaps = page.locator("main p:not(.atlas-save):visible").evaluate_all(
        """all => all.filter(p => getComputedStyle(p).position !== "absolute").flatMap(p => {
            let next = p.nextElementSibling;
            while (next && !next.getClientRects().length) next = next.nextElementSibling;
            const end = p.getBoundingClientRect().bottom;
            return next ? [next.getBoundingClientRect().top - end] : [];
        })"""
    )
    assert gaps
    assert min(gaps) >= 8


def test_open_section_outlines(public_page: Page, public_site_url: str) -> None:
    """An open lung contour has a stroke but must not acquire a closing chord and fill."""
    page = public_page
    page.goto(public_site_url + "/human-holonomic-atlas/body.html#structure/female/lungs")
    page.locator("#wname").filter(has_text="Lungs").wait_for()
    # The first two samples lie well inside the open and closed paths respectively.
    for model, index, samples in (
        ("female", 40, [[321, 236], [343, 182], [383, 225]]),
        ("male", 36, [[339, 214], [419, 232], [376, 192]]),
    ):
        page.locator("#ws").select_option(model)
        page.locator("#wl").fill(str(index))
        empty, filled, edge = page.locator("#wx").evaluate(
            """(canvas, points) => points.map(([x, y]) =>
                canvas.getContext('2d').getImageData(x, y, 1, 1).data[3])""",
            samples,
        )
        assert empty == 0
        assert 0 < filled < edge
        assert edge >= 200
        count = "1 open contour" if model == "female" else "3 open contours"
        assert page.locator("#wopen").inner_text().strip() == f"Lungs · {count} shown without fill."
    page.locator("#wl").fill("0")
    assert page.locator("#wopen").inner_text() == ""


def test_whole_body_references(public_page: Page, public_site_url: str) -> None:
    """Exercise the shipped section viewer with both source geometries and narrow reflow."""
    page = public_page
    page.goto(public_site_url + "/human-holonomic-atlas/")
    _follow(page, page.get_by_role("link", name="Whole-body sections"), "body.html")
    page.locator("#wi").filter(has_text="/ 165").wait_for()
    page.locator("#wo").select_option("ovaries")
    assert page.locator("#wstatus").inner_text() == "Selected · Ovaries"
    section = page.locator("#wx")
    before = section.evaluate("el => el.toDataURL()")
    page.locator("#wfit").click()
    assert section.evaluate("el => el.toDataURL()") != before
    page.locator("#ws").select_option("male")
    assert page.locator("#wo").input_value() == "heart"
    assert page.locator("#wo option[value=ovaries]").count() == 0
    assert "/ 182" in page.locator("#wi").inner_text()
    page.locator("#wo").select_option("prostate")
    assert page.locator("#wstatus").inner_text() == "Selected · Prostate"
    fixed = section.evaluate("el => el.toDataURL()")
    page.locator("#wr").fill("90")
    assert section.evaluate("el => el.toDataURL()") == fixed
    page.locator("#wl").press("End")
    assert page.locator("#wnext").is_disabled()
    page.locator("#wl").press("Home")
    assert page.locator("#wprev").is_disabled()
    page.set_viewport_size({"width": 360, "height": 800})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    _follow(page, page.get_by_role("link", name="Overview"), "index.html")
    assert page.locator("#hzHuman").is_visible()


def test_overview_pairs_only_matching_structures(public_page: Page, public_site_url: str) -> None:
    """Read shaded pixels and follow focus through the two real reference drawings."""
    page = public_page
    # An earlier test may leave the shared page narrow, and the theme switch is hidden there.
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(public_site_url + "/human-holonomic-atlas/")
    page.wait_for_function(
        "document.querySelectorAll('.atlas-model canvas:not([hidden])').length === 2"
    )
    surfaces = page.locator(".atlas-model canvas").evaluate_all(
        """models => models.map(el => {
          const image = el.getContext('2d').getImageData(0, 0, el.width, el.height);
          const colours = new Set();
          let solid = 0;
          for (let i = 0; i < image.data.length; i += 4) {
            if (image.data[i+3] === 255) {
              solid++;
              colours.add(image.data[i+1]);
            }
          }
          return [solid, colours.size];
        })"""
    )
    for solid, colours in surfaces:
        assert solid > 10000 and colours > 20
    assert surfaces[0] != surfaces[1]
    assert page.locator(".atlas-start li a").evaluate_all(
        """links => links.length === 39 && links.every(link => {
          const glyph = link.querySelector('svg[aria-hidden=true] path');
          const address = link.getAttribute('href');
          const path = document.querySelector(`.atlas-model a[href="${address}"] path`);
          return glyph && glyph.isEqualNode(path);
        })"""
    )
    for title, expected in (
        ("Kidneys", ("female", "male")),
        ("Ovaries", ("female",)),
        ("Prostate", ("male",)),
    ):
        link = page.locator(".atlas-start li").get_by_role("link", name=title, exact=True)
        link.focus()
        assert page.locator("#structureName").inner_text() == title
        assert page.locator(".atlas-figure a.atlas-match").count() == len(expected)
        for model in expected:
            assert page.locator(f".atlas-{model} a.atlas-match").count() == 1
    page.keyboard.press("Tab")
    focused = page.locator(".atlas-start li a:focus")
    assert focused.inner_text() == page.locator("#structureName").inner_text()
    caption = page.locator("#structureName")
    ink = caption.evaluate("el => getComputedStyle(el).color")
    page.locator(".theme-toggle").click()
    assert page.locator("main").evaluate("el => getComputedStyle(el).colorScheme") == "light"
    assert caption.evaluate("el => getComputedStyle(el).color") == ink
    # A theme-wide SVG background would hide the surface under the vector links.
    assert page.locator(".atlas-model svg").evaluate_all(
        "nodes => nodes.every(el => getComputedStyle(el).backgroundColor === 'rgba(0, 0, 0, 0)')"
    )
    # The browser remembers the theme for the tests that follow.
    page.locator(".theme-toggle").click()
    assert page.locator("main").evaluate("el => getComputedStyle(el).colorScheme") == "dark"
    for width in (1280, 768, 390, 320):
        page.set_viewport_size({"width": width, "height": 800})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        boxes = page.locator(".atlas-model svg").evaluate_all(
            "figures => figures.map(el => el.getBoundingClientRect().toJSON())"
        )
        assert boxes[0]["bottom"] == pytest.approx(boxes[1]["bottom"], abs=0.1)
        assert boxes[0]["width"] == pytest.approx(boxes[1]["width"], abs=0.1)
        assert page.locator(".atlas-origins a").evaluate_all(
            "links => links[0].clientHeight === links[1].clientHeight"
        )
        assert page.locator(".atlas-origins span").evaluate_all(
            "([a, b]) => a.getBoundingClientRect().top === b.getBoundingClientRect().top"
        )


def test_an_organ_of_the_drawing_opens_its_card(public_page: Page, public_site_url: str) -> None:
    """Follow a kidney of the male drawing and read its position in both references."""
    page = public_page
    page.goto(public_site_url + "/human-holonomic-atlas/")
    assert page.locator(".atlas-figure a:not([tabindex='-1'])").count() == 0
    kidneys = page.locator(".atlas-male a[href$='/kidneys'] path")
    box = kidneys.bounding_box()
    assert box is not None
    caption = page.locator("#structureName")
    assert caption.inner_text() == "Female and male reference body"
    # The spine lies between the two kidneys, so aim at the left edge of the drawing.
    left = box["x"] + box["width"] * 0.12
    middle = box["y"] + box["height"] * 0.5
    page.mouse.move(left, middle)
    assert caption.inner_text() == "Kidneys"
    assert page.locator(".atlas-figure .atlas-match").count() == 2
    assert page.locator(".atlas-start li a.atlas-match").inner_text() == "Kidneys"
    page.mouse.move(1, 1)
    assert caption.inner_text() == "Female and male reference body"
    assert page.locator(".atlas-start .atlas-match").count() == 0
    page.mouse.click(left, middle)
    page.wait_for_url("**/human-holonomic-atlas/body.html#structure/male/kidneys")
    shape = page.locator("#wshape")
    shape.wait_for()
    assert page.locator("#ws").input_value() == "male"
    assert page.locator("#wname").inner_text() == "Kidneys · what this atlas holds"
    assert shape.inner_text() == (
        "In 13 of 182 sections, from 560 to 680 mm below the top of the head. "
        "At most 205 mm from side to side and 60 mm from front to back in one section."
    )
    card = page.locator("#wcard")
    nothing = card.get_by_text("None. This atlas holds no measurement of this structure.")
    assert nothing.is_visible()
    assert card.get_by_role("link", name="male reference", exact=True).is_visible()
    assert card.get_by_role("link", name="female reference").count() == 0
    page.locator("#ws").select_option("female")
    assert shape.inner_text() == (
        "In 12 of 165 sections, from 570 to 680 mm below the top of the head. "
        "At most 222 mm from side to side and 69 mm from front to back in one section."
    )
    assert card.get_by_role("link", name="female reference").is_visible()
    page.locator("#wo").select_option("optic")
    assert shape.inner_text().startswith("In 1 of 165 sections, at 100 mm below")
    page.locator("#wo").select_option("skin")
    assert not nothing.is_visible()
    assert card.get_by_role("listitem").count() == 3


def test_a_card_opens_the_sample_that_it_names(public_page: Page, public_site_url: str) -> None:
    """Each link of a card selects its own sample on the page with the measurements."""
    page = public_page
    body = public_site_url + "/human-holonomic-atlas/body.html#structure/female/"
    page.goto(body + "vessels")
    _follow(page, page.get_by_role("link", name="pig blood"), "conditions.html#blood")
    assert page.locator("#fitLabel").inner_text() == "Blood · Conductivity"
    page.evaluate("location.hash='muscle'")
    page.locator("#fitLabel").filter(has_text="Muscle · Conductivity").wait_for()
    page.goto(body + "skin")
    _follow(page, page.get_by_role("link", name="Isolated pig skin"), "conditions.html#pig-skin")
    assert page.locator("#specimenKind").evaluate("el => el.selectedIndex") == 1
    assert "isolated pig skin" in page.locator("#protocol").inner_text()
    page.goto(body + "skin")
    _follow(page, page.get_by_role("link", name="Human forearm skin"), "conditions.html")
    assert page.locator("#specimenKind").evaluate("el => el.selectedIndex") == 0
    page.goto(body + "skin")
    _follow(page, page.get_by_role("link", name="Wet rat skin"), "index.html#wet-skin")
    assert page.locator("#mtCurrent").inner_text().startswith("Wet skin · ")
    page.wait_for_function(
        "() => { const top = document.getElementById('mat').getBoundingClientRect().top;"
        " return top > -1 && top < innerHeight / 2 }"
    )


@pytest.mark.parametrize(
    ("structure", "link", "target", "readout", "text"),
    [
        ("female/liver", "pig liver", "conditions.html#liver", "#fitLabel", "Liver · Conduct"),
        ("male/fat", "Pig fat", "conditions.html#fat", "#fitLabel", "Fat · Conductivity"),
        ("male/thighs", "Pig muscle", "conditions.html#muscle", "#fitLabel", "Muscle · Conduct"),
        ("male/visceral", "pig blood", "conditions.html#blood", "#fitLabel", "Blood · Conduct"),
        ("female/breasts", "Mammary tissue of rats", "index.html#mammary", "#mtCurrent", "Mammary"),
        ("female/fat", "Fat of the human forearm", "index.html#human", "#human h2", "Conductivity"),
    ],
)
def test_a_card_of_a_new_organ_opens_its_sample(
    public_page: Page,
    public_site_url: str,
    structure: str,
    link: str,
    target: str,
    readout: str,
    text: str,
) -> None:
    """A structure without own values leads to the nearest tissue that was measured."""
    page = public_page
    page.goto(f"{public_site_url}/human-holonomic-atlas/body.html#structure/{structure}")
    card = page.locator("#wcard")
    source = card.get_by_role("link", name=link, exact=True)
    source.wait_for()
    assert card.get_by_text("None. This atlas holds no measurement").is_hidden()
    _follow(page, source, target)
    page.locator(readout).filter(has_text=text).wait_for()


def test_a_card_says_what_a_group_holds(public_page: Page, public_site_url: str) -> None:
    """A sampled or partial structure carries its own note, and no other one."""
    page = public_page
    page.goto(public_site_url + "/human-holonomic-atlas/body.html#structure/male/fat")
    notes = page.locator("#wcard [data-note]")
    notes.filter(has_text="These are samples").wait_for()
    for key, words in (("legs", "no bones of the feet"), ("thighs", "One muscle"), ("heart", "")):
        page.locator("#wo").select_option(key)
        shown = [note.inner_text() for note in notes.all() if note.is_visible()]
        assert len(shown) == bool(words)
        assert all(words in note for note in shown)


def test_a_click_selects_the_outline_under_it(public_page: Page, public_site_url: str) -> None:
    """A click on a straight part of an outline selects it, and a click beside it does not."""
    page = public_page
    page.goto(public_site_url + "/human-holonomic-atlas/body.html#structure/male/liver")
    page.locator("#wname").filter(has_text="Liver · ").wait_for()
    height = int(page.locator("#wd").inner_text().split()[0])
    pack = read_pack()
    skin = decode(pack["male"])[-1]
    # The canvas fits the widest section of the skin, 1,040 mm, into 760 of its 800 pixels.
    spans = [[x for _closed, points in section for x, _y in points] for section in skin]
    assert max(max(span) - min(span) for span in spans) == 1040
    scale = 760 / 1040
    # The middle of the longest straight part of the skin lies far from its corner points.
    parts = [
        (((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2, (a[0] + b[0]) / 2, (a[1] + b[1]) / 2))
        for _closed, points in skin[(height - pack["first"]) // pack["step"]]
        for a, b in itertools.pairwise(points)
    ]
    length, x, y = max(parts)
    assert length > 30**2
    canvas = page.locator("#wx")
    box = canvas.bounding_box()
    assert box is not None
    ratio = box["width"] / 800
    canvas.click(position={"x": 5, "y": 5})
    assert page.locator("#wo").input_value() == "liver"
    canvas.click(position={"x": (400 + x * scale) * ratio, "y": (195 + y * scale) * ratio})
    assert page.locator("#wo").input_value() == "skin"


def test_missing_outlines_are_named(
    public_page: Page, public_site_url: str, tmp_path: Path
) -> None:
    """The page says so when the file with the outlines does not arrive or is an older one."""
    page = public_page
    url = public_site_url + "/human-holonomic-atlas/body.html"
    message = page.locator("#wstatus").filter(has_text="Sections unavailable. Reload the page")
    page.route("**/atlas-body-sections.js", lambda route: route.abort())
    page.goto(url)
    message.wait_for()
    page.unroute("**/atlas-body-sections.js")
    page.reload()
    page.locator("#wi").filter(has_text="/ 165").wait_for()
    saved = tmp_path / "body.html"
    source = (SITE / "body.html").read_text(encoding="utf-8")
    saved.write_text(whole_body(source, json.dumps(read_pack() | {"version": 2})), encoding="utf-8")
    page.goto(saved.as_uri())
    message.wait_for()
    # A truncated data block must reach the same error state as an old pack.
    saved.write_text(whole_body(source, '{"version":'), encoding="utf-8")
    page.reload()
    message.wait_for()


def test_a_card_names_its_structure_on_the_3d_body(public_page: Page, public_site_url: str) -> None:
    """Each structure that the 3D body shows links to it there. The others have no link."""
    page = public_page
    page.goto(public_site_url + "/human-holonomic-atlas/body.html#structure/male/kidneys")
    link = page.get_by_role("link", name="Show it on the 3D body")
    link.wait_for()
    shown = set()
    pack = read_pack()
    for model in MODELS:
        page.locator("#ws").select_option(model)
        for key in page.locator("#wo option").evaluate_all("all => all.map(o => o.value)"):
            page.locator("#wo").select_option(key)
            assert page.locator("#wmodel").is_visible() == (key not in pack[model]["atlasOnly"])
            if key in pack[model]["atlasOnly"]:
                continue
            target = link.evaluate("a => a.href")
            assert target == f"{public_site_url}/sensory/#structure/{model}/{key}"
            shown.add(target)
    assert len(shown) == 31


def test_the_3d_body_leads_back_to_the_card(public_page: Page, public_site_url: str) -> None:
    """A card opens its structure on the 3D body, and the 3D body links back to that card."""
    page = public_page
    page.goto(public_site_url + "/human-holonomic-atlas/body.html#structure/female/uterus")
    page.get_by_role("link", name="Show it on the 3D body").click()
    page.wait_for_url("**/sensory/#structure/female/uterus")
    card = page.get_by_role("link", name="Uterus and cervix · Human Holonomic Atlas")
    card.wait_for()
    assert page.get_by_label("Reference anatomy").input_value() == "female"
    assert page.locator(".thorax-layers input:checked").count() == 1
    _follow(page, card, "body.html#structure/female/uterus")
    page.locator("#wname").filter(has_text="Uterus and cervix · what this atlas holds").wait_for()


def test_a_structure_address_is_checked(public_page: Page, public_site_url: str) -> None:
    """A missing structure is named as missing, and a structure clears the site of a sensor."""
    page = public_page
    url = public_site_url + "/human-holonomic-atlas/body.html"
    unknown = "The link names a structure that this atlas does not have."
    for suffix, model, title, missing in (
        (
            "structure/female/prostate",
            "female",
            "Heart",
            "The female reference has no structure “Prostate”.",
        ),
        ("structure/female/missing", "female", "Heart", unknown),
        ("structure/female/liver", "female", "Liver", ""),
        (
            "structure/male/breasts",
            "male",
            "Heart",
            "The male reference has no structure “Breasts”.",
        ),
        ("structure/scan/skin", "female", "Heart", unknown),
        ("structure/male/skin/1", "female", "Heart", unknown),
        ("structure/male/prostate", "male", "Prostate", ""),
        ("", "female", "Heart", ""),
    ):
        page.goto("about:blank")
        page.goto(f"{url}#{suffix}")
        page.locator("#wname").filter(has_text=f"{title} · ").wait_for()
        assert page.locator("#ws").input_value() == model
        assert page.locator("#wmissing").inner_text() == (
            f"{missing} Shown: {title}, {model} reference." if missing else ""
        )
    page.evaluate("location.hash='hra1/female/4252'")
    page.locator("#worigin").wait_for()
    page.evaluate("location.hash='structure/'")
    page.locator("#wmissing").filter(has_text=unknown).wait_for()
    assert page.locator("#worigin").is_visible()
    assert "below site" in page.locator("#wd").inner_text()
    page.evaluate("location.hash='structure/male/ducts'")
    page.locator("#wname").filter(has_text="Seminal vesicle and ducts · ").wait_for()
    assert page.locator("#wmissing").inner_text() == ""
    assert page.locator("#worigin").is_hidden()
    assert "site" not in page.locator("#wd").inner_text()


@pytest.mark.parametrize("width", [390, 1280])
def test_a_missing_structure_keeps_the_view(
    public_page: Page, public_site_url: str, width: int
) -> None:
    """A link or a change of the body never shows another organ without saying so."""
    page = public_page
    page.set_viewport_size({"width": width, "height": 844})
    page.goto(public_site_url + "/human-holonomic-atlas/body.html#structure/female/uterus")
    name, missing = page.locator("#wname"), page.locator("#wmissing")
    name.filter(has_text="Uterus and cervix · ").wait_for()
    section = page.locator("#wi").inner_text()
    page.evaluate("location.hash='structure/male/uterus'")
    absent = "The male reference has no structure “Uterus and cervix”. Shown: "
    missing.filter(has_text=f"{absent}Uterus and cervix, female reference.").wait_for()
    box = missing.bounding_box()
    assert box and box["y"] >= 0 and box["y"] + box["height"] <= 845
    assert (page.locator("#ws").input_value(), page.locator("#wi").inner_text()) == (
        "female",
        section,
    )
    page.locator("#wnext").click()
    assert missing.inner_text() == ""
    page.locator("#ws").select_option("male")
    assert missing.inner_text() == f"{absent}Heart, male reference."
    page.locator("#wo").select_option("kidneys")
    assert missing.inner_text() == ""
    page.locator("#ws").select_option("female")
    assert name.inner_text().startswith("Kidneys · ")
    assert missing.inner_text() == ""


def test_sample_requires_study_script(public_page: Page, public_site_url: str) -> None:
    """A failed study script must leave the sample picker disabled."""
    page = public_page
    page.route("**/atlas-conditions.js", lambda route: route.abort())
    page.goto(public_site_url + "/human-holonomic-atlas/conditions.html")
    assert page.locator("#specimenKind").is_disabled()
    page.unroute("**/atlas-conditions.js")
    page.reload()
    assert page.locator("#specimenKind").is_enabled()


def test_atlas_context(public_page: Page, public_site_url: str) -> None:
    """Keep unavailable combinations empty and isolate local comparisons by site."""
    page = public_page
    page.goto(public_site_url + "/human-holonomic-atlas/body.html")
    _follow(page, page.get_by_role("link", name="Hydration and temperature"), "conditions.html")
    assert page.locator("#bath").is_hidden()
    page.locator("#specimenKind").select_option(index=1)
    page.locator("#signalKind").select_option(index=2)
    page.locator("#bath").select_option("12")
    assert page.locator("#fitValue").inner_text() == "No published fit"
    assert not page.locator("#fitPlot polyline").count()
    page.locator("#bath").select_option("42")
    assert page.locator("#elapsed").get_attribute("max") == "6"
    assert "outside the fit window" in page.locator("#fitNote").inner_text()
    page.locator("#personal").click()
    visits = page.locator("#visits")
    visits.fill("30,5,1\n31,4,2\n33,8,3\n34,20,10")
    summary = page.locator("#localSummary")
    assert "Median 2 µS · change +8 µS" in summary.inner_text()
    assert "outside prior range" in summary.inner_text()
    visits.fill("30,5,1\n31,4,2\n33,8,3\n34,20,NaN")
    assert summary.inner_text().startswith("Check row 4")
    assert "Median" not in summary.inner_text()
    page.locator("#demoVisits").click()
    page.locator("#kinetics").click()
    assert visits.input_value() == ""
    page.set_viewport_size({"width": 360, "height": 800})
    for panel in ("kinetics", "dielectric", "personal"):
        page.locator("#" + panel).click()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_atlas_motion(public_page: Page, public_site_url: str) -> None:
    page = public_page
    page.goto(public_site_url + "/human-holonomic-atlas/")
    _follow(page, page.get_by_role("link", name="Motion across phases"), "motion.html")
    assert "Synthetic example" in page.inner_text("#moSource")
    assert page.locator("#moPlot g").count() == 40
    page.select_option("#moPhase", "30")
    rigid = page.locator("#moStats tr").nth(2).locator("td")
    assert rigid.all_text_contents() == ["0.000"] * 4
    combined = page.locator("#moStats tr").last.locator("td")
    assert combined.all_text_contents() == ["0.000"] * 4
    page.select_option("#moPoint", index=8)
    assert "Point 9 · held-out group" in page.inner_text("#moDetail")
    page.select_option("#moPhase", "60")
    assert page.input_value("#moPoint") == "8"
    for model in ("2", "3", "4"):
        page.select_option("#moModel", model)
        page.click("#moPeak")
        worst = page.locator("#moStats tr").nth(int(model)).locator("td").last.inner_text()
        assert page.inner_text("#moDetail").endswith(f"error {worst} mm")
    page.get_by_text("Compare a local series").click()
    points = [[i, i % 3, i % 5] for i in range(20)]
    translated = [[x + 3, y + 4, z] for x, y, z in points]
    series = {
        "unit": "mm",
        "frame": "common-xyz",
        "reference": "00",
        "phases": {"00": points, "10": translated},
    }

    def upload() -> None:
        page.set_input_files(
            "#moFile",
            {
                "name": "test.json",
                "mimeType": "application/json",
                "buffer": json.dumps(series).encode(),
            },
        )

    upload()
    page.get_by_text("Local series", exact=False).filter(has_text="20 points").wait_for()
    assert page.locator("#moStats tr").first.locator("td").all_text_contents() == ["5.000"] * 4
    assert rigid.all_text_contents() == ["0.000"] * 4
    assert page.locator("#moPoint option").count() == 20
    assert not page.locator("#moExample").is_visible()
    assert "nearest training point 5.385 mm" in page.inner_text("#moDetail")
    # Change only the held-out observation. It must not influence its own prediction.
    translated[0][2] += 7
    upload()
    page.get_by_text("Rigid + local error 7.000 mm", exact=False).wait_for()
    assert combined.last.inner_text() == "7.000"
    _repeat_field(page, json.dumps(series), "10", "#moFile")
    page.get_by_text("Invalid series", exact=False).wait_for()
    assert "Synthetic example" in page.inner_text("#moSource")
    upload()
    page.get_by_text("Rigid + local error 7.000 mm", exact=False).wait_for()
    series["unit"] = "cm"
    upload()
    page.get_by_text("Invalid series", exact=False).wait_for()
    assert "Synthetic example" in page.inner_text("#moSource")
    page.click("#moClear")
    assert not page.inner_text("#moError")
    page.set_viewport_size({"width": 360, "height": 800})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_motion_interior(public_page: Page, public_site_url: str) -> None:
    """Review disjoint occupied slices without retaining a rejected local report."""
    page = public_page
    page.goto(public_site_url + "/human-holonomic-atlas/motion.html")
    _open_viewer(page, "Organ motion by slice")
    page.set_viewport_size({"width": 360, "height": 800})
    assert "Synthetic example" in page.inner_text("#source")
    assert page.locator("#organ option").all_text_contents() == ["Heart", "Liver"]
    assert "Slice " in page.inner_text("#readout")
    assert page.is_hidden("#clear")
    shared = dict(
        voxels=4,
        outside_fit_hull=0,
        outside_source_grid=0,
        mean_shift_mm=2,
        max_shift_mm=3,
        min_jacobian=0.8,
        max_jacobian=1.2,
    )
    slices = [
        dict(shared, k=1, mean_jacobian=0.8),
        dict(shared, k=17, mean_jacobian=1.1, mean_shift_mm=3, outside_fit_hull=1),
    ]
    layer = dict(
        shared,
        slices=slices,
        voxels=8,
        outside_fit_hull=1,
        mean_shift_mm=2.5,
        reference_mm3=80,
        predicted_mm3=76,
    )
    data = dict(
        schema="fluctara.motion.surface.v1",
        phase="50",
        reference="10",
        model="rigid_plus_local",
        scope="regional_visualization_only",
        interior=dict(method="voxel_center_forward_jacobian", layers=dict(Heart=layer)),
    )

    def upload() -> None:
        page.set_input_files(
            "#file",
            {
                "name": "local.json",
                "mimeType": "application/json",
                "buffer": json.dumps(data).encode(),
            },
        )

    upload()
    page.get_by_text("Slice 17 ·", exact=False).wait_for()
    assert "0.076 mL" in page.inner_text("#stats")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.select_option("#metric", "mean_jacobian")
    assert "Slice 1 ·" in page.inner_text("#readout")
    page.locator("#slice").press("ArrowRight")
    assert "Slice 17 ·" in page.inner_text("#readout")
    page.click("#peak")
    assert "-20.000%" in page.inner_text("#readout")
    _repeat_field(page, json.dumps(data), "mean_jacobian")
    page.get_by_text("Invalid report", exact=False).wait_for()
    assert page.is_hidden("#review")
    for key, value in [("k", 1), ("mean_jacobian", 0), ("outside_fit_hull", 5), ("voxels", 5)]:
        original = slices[1][key]
        slices[1][key] = value
        upload()
        page.get_by_text("Invalid report", exact=False).wait_for()
        assert not page.inner_text("#readout")
        assert page.is_hidden("#review")
        slices[1][key] = original
        upload()
        page.get_by_text("Slice 17 ·", exact=False).wait_for()
    assert page.inner_text("#source") == "Local prediction · phase 10 → 50"
    page.click("#clear")
    assert "Synthetic example" in page.inner_text("#source")
    assert "0.076 mL" not in page.inner_text("#stats")
    assert page.is_hidden("#clear")


def test_phase_comparison(public_page: Page, public_site_url: str) -> None:
    """Compare fixed phase baselines, flag a truncated region and reject bad summaries."""
    page = public_page
    page.goto(public_site_url + "/human-holonomic-atlas/motion.html")
    _open_viewer(page, "Motion against phase masks")
    page.set_viewport_size({"width": 360, "height": 800})

    def model(value: float) -> dict[str, float | dict[str, float]]:
        return dict(
            forward=dict(mean_mm=value, p95_mm=value + 1),
            reverse=dict(mean_mm=value + 2, p95_mm=value + 3),
            mean_mm=value + 1,
            hd95_mm=value + 3,
            held_out_mean_mm=value + 4,
        )

    boundary = dict(faces=60, scored=58, touches_edge=False)
    models = dict(unchanged=model(1), rigid=model(2), rigid_plus_local=model(3))
    other = dict(unchanged=model(4), rigid=model(2), rigid_plus_local=model(0))
    report = dict(
        schema="fluctara.motion.validation.v1",
        label=2,
        reference="10",
        source=boundary,
        held_out=[3, 7],
        margin_mm=10,
        phases={
            "50": dict(target=dict(boundary, touches_edge=True), models=other),
            "00": dict(target=boundary, models=models),
        },
    )

    def upload() -> None:
        page.set_input_files(
            "#file",
            {
                "name": "report.json",
                "mimeType": "application/json",
                "buffer": json.dumps(report).encode(),
            },
        )

    assert "Synthetic example" in page.inner_text("#source")
    assert page.locator("#phase option").all_text_contents() == ["30", "60"]
    assert page.locator("#rows tr").count() == 2
    _repeat_field(page, json.dumps(report), "mean_mm")
    page.get_by_text("Invalid comparison", exact=False).wait_for()
    assert page.is_hidden("#review")
    page.click("#clear")
    assert "Synthetic example" in page.inner_text("#source")
    upload()
    page.get_by_text("The selected region", exact=False).wait_for()
    assert page.locator("#chart strong").all_text_contents() == ["2.000 mm", "3.000 mm", "4.000 mm"]
    assert "0.500 mm lower" in page.inner_text("#result")
    page.select_option("#phase", "50")
    page.select_option("#metric", "hd95_mm")
    assert page.locator("#chart strong").all_text_contents() == ["7.000 mm", "5.000 mm", "3.000 mm"]
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert page.inner_text("#source").startswith("Local comparison · reference 10")
    page.click("#clear")
    assert page.locator("#phase option").all_text_contents() == ["30", "60"]
    assert not page.inner_text("#edge")
    models["rigid"]["hd95_mm"] = 0
    upload()
    page.get_by_text("Invalid comparison", exact=False).wait_for()
    assert page.is_hidden("#review")


def test_cohort_waits_for_viewer(public_page: Page, public_site_url: str) -> None:
    """Withhold the deferred script until the public file controls are visible."""
    from playwright.sync_api import Route

    page = public_page
    pending: list[Route] = []
    page.route("**/js/atlas-cohort.js", lambda route: pending.append(route), times=1)
    with page.expect_request("**/js/atlas-cohort.js"):
        page.goto(public_site_url + "/human-holonomic-atlas/cohort.html", wait_until="commit")
    button = page.get_by_role("button", name="Open cohort")
    button.wait_for()
    try:
        assert button.is_disabled()
        assert page.is_hidden("#review")
        assert page.locator("#file").is_disabled()
    finally:
        pending[0].continue_()
    page.wait_for_load_state("domcontentloaded")
    assert button.is_enabled()
    assert page.locator("#file").is_enabled()


def test_cohort_example(public_page: Page, public_site_url: str) -> None:
    """Start with paired estimates of the example and drop them all for a file."""
    page = public_page
    page.goto(public_site_url + "/human-holonomic-atlas/cohort.html")
    assert "Synthetic example" in (page.text_content("#kind") or "")
    assert page.locator("#breakdown dd").all_text_contents() == ["4 / 6", "124", "1", "1"]
    assert page.locator("#rows svg").count() == 4
    assert page.locator("#rows .reason").all_text_contents() == [
        "Pose rejected",
        "Local fit rejected",
    ]
    assert page.locator("#chart strong").all_text_contents() == ["0.911 mm", "0.674 mm"]
    assert "tied in 1" in page.inner_text("#result")
    metric = dict(mean=1, rms=2, p95=3, max=5)
    data = dict(
        schema="fluctara.motion.cohort.v1",
        unit="mm",
        fit_count=32,
        cases=[dict(points=42, status="ok", rigid=metric, local=dict(metric, mean=0.9999))],
    )
    with page.expect_file_chooser() as chooser:
        page.locator("#load").click()
    chooser.value.set_files(
        dict(name="test.json", mimeType="application/json", buffer=json.dumps(data).encode())
    )
    page.locator("#kind").filter(has_text="Local cohort").wait_for()
    assert "synthetic" not in page.inner_text("#pairTitle")
    assert page.locator("#breakdown dd").all_text_contents() == ["1 / 1", "10", "0", "0"]
    assert page.locator("#rows td").last.inner_text() == "−1.00e-4"
    page.select_option("#metric", "max")
    assert page.locator("#rows td").last.inner_text() == "0.000"
    assert "tied" in page.inner_text("#range")
    page.locator("#clear").click()
    assert "Synthetic example" in (page.text_content("#kind") or "")
    assert page.is_hidden("#clear")
    assert page.locator("#breakdown dd").all_text_contents() == ["4 / 6", "124", "1", "1"]


def test_landmark_cohort(public_page: Page, public_site_url: str) -> None:
    """A rejected fit must never enter paired summaries."""
    page = public_page
    page.goto(public_site_url + "/human-holonomic-atlas/validation.html")
    _open_viewer(page, "Landmark error by scan pair")
    metric = dict(mean=1, rms=2, p95=3, max=5)
    cases = [
        dict(points=50, status="pose", rigid=None, local=None),
        dict(points=60, status="bound", rigid=metric, local=None),
    ]

    def upload(**metadata: object) -> None:
        data: dict[str, object] = dict(
            schema="fluctara.motion.cohort.v1", unit="mm", fit_count=32, cases=cases
        )
        data.update(metadata)
        with page.expect_file_chooser() as chooser:
            page.get_by_role("button", name="Open cohort").click()
        chooser.value.set_files(
            dict(name="cohort.json", mimeType="application/json", buffer=json.dumps(data).encode())
        )

    upload()
    page.get_by_text("No paired estimates available.").wait_for()
    assert page.locator("#rows tr").count() == 2
    cases.append(dict(points=100, status="ok", rigid=metric, local=dict(metric, mean=2)))
    upload()
    page.get_by_text("Higher in 1", exact=False).wait_for()
    assert "1 of 3 pairs · 68" in page.inner_text("#source")
    page.select_option("#metric", "p95")
    assert page.locator("#chart strong").all_text_contents() == ["3.000 mm", "3.000 mm"]
    declared = dict(
        schema="fluctara.motion.cohort.v2", reference_modality="optical", target_modality="mri"
    )
    upload(**declared)
    page.get_by_text("Optical → MRI", exact=False).wait_for()
    assert "1 of 3 pairs · 68" in page.inner_text("#source")
    _repeat_field(page, json.dumps(dict(**declared, unit="mm", fit_count=32, cases=cases)), "mean")
    page.get_by_text("Invalid cohort", exact=False).wait_for()
    assert not page.inner_text("#protocol")
    # A large translation can put a held-out error beyond the input cube.
    extreme = dict.fromkeys(metric, 37500 * 3**0.5)
    cases.append(dict(points=33, status="ok", rigid=extreme, local=extreme))
    upload(**declared)
    page.get_by_text("Extreme residual", exact=False).wait_for()
    assert "64951.905" in page.locator("#rows tr").last.inner_text()
    assert "2 of 4 pairs" in page.inner_text("#source")
    extreme.update(dict.fromkeys(metric, 1000001))
    upload(**declared)
    page.get_by_text("Invalid cohort", exact=False).wait_for()
    assert not page.inner_text("#blocked")
    cases.pop()
    for extra in ({"subject": 1}, {"target_modality": "toString"}):
        upload(**(declared | extra))
        page.get_by_text("Invalid cohort", exact=False).wait_for()
        assert page.is_hidden("#review")
        assert not page.inner_text("#protocol")
    upload()
    page.get_by_text("grouping unknown", exact=False).wait_for()
    cases[-1]["status"] = "bound"
    upload()
    page.get_by_text("Invalid cohort", exact=False).wait_for()
    assert page.locator("#rows tr").count() == 0


def test_atlas_section_overview_and_depth(public_page: Page, public_site_url: str) -> None:
    """Drive the overview and verify that projection changes keep the same cross-section."""
    page = public_page
    page.goto(public_site_url + "/human-holonomic-atlas/")
    stack = page.get_by_role("slider", name="Forearm section overview")
    stack.press("End")
    assert page.locator("#armLevel").input_value() == "4"
    assert stack.get_attribute("aria-valuenow") == "5"
    page.locator("#armSide").select_option(index=1)
    stack.press("Home")
    assert "Left forearm · Z index 1870" in page.locator("#sliceInfo").inner_text()
    assert stack.get_attribute("aria-valuetext") == "Left forearm · Section 1 of 5"
    _follow(page, page.get_by_role("link", name="Whole-body sections"), "body.html")
    page.locator("#wi").filter(has_text="/ 165").wait_for()
    for specimen in ("female", "male"):
        page.locator("#ws").select_option(specimen)
        canvas = page.locator("#wb")
        section = page.locator("#wx").evaluate("c=>c.toDataURL()")
        front = canvas.evaluate("c=>c.toDataURL()")
        page.locator("#wr").fill("90")
        turned = canvas.evaluate("c=>c.toDataURL()")
        assert front != turned
        page.locator("#wdepth").click()
        assert canvas.evaluate("c=>c.toDataURL()") != turned
        page.locator("#wdepth").click()
        page.locator("#wreset").click()
        assert canvas.evaluate("c=>c.toDataURL()") == front
        assert page.locator("#wx").evaluate("c=>c.toDataURL()") == section


def test_atlas_theme_preserves_section_and_contrast(
    public_page: Page, public_site_url: str
) -> None:
    """Follow the shared theme without recolouring or resetting the user's reference."""
    page = public_page
    page.set_viewport_size({"width": 1280, "height": 900})
    page.goto(public_site_url + "/human-holonomic-atlas/body.html")
    page.locator("#wi").filter(has_text="/ 165").wait_for()
    page.locator("#wr").fill("90")
    page.locator("#wnext").click()
    section = page.locator("#wi").inner_text()
    pixels = page.locator("#wx").evaluate("canvas => canvas.toDataURL()")
    toggle = page.locator(".theme-toggle")
    toggle.click()
    assert page.locator("main").evaluate("e => getComputedStyle(e).colorScheme") == "light"
    assert page.locator("#wx").evaluate("canvas => canvas.toDataURL()") == pixels
    assert page.locator("#wi").inner_text() == section
    assert page.locator("#wr").input_value() == "90"
    for name in (
        "index",
        "body",
        "motion",
        "cohort",
        "interior",
        "conditions",
        "validation",
        "review",
    ):
        page.goto(f"{public_site_url}/human-holonomic-atlas/{name}.html")
        assert page.locator("main").evaluate(
            "e => getComputedStyle(e).backgroundColor === "
            "getComputedStyle(document.body).backgroundColor"
        ), name
    toggle.click()
    assert page.locator("main").evaluate("e => getComputedStyle(e).colorScheme") == "dark"


def test_sampled_structure_navigation(public_page: Page, public_site_url: str) -> None:
    """Visit genuine source levels by touch and keys, including a single-section structure."""
    browser = public_page.context.browser
    assert browser is not None
    page = browser.new_page(viewport={"width": 390, "height": 850}, has_touch=True)
    try:
        page.goto(public_site_url + "/human-holonomic-atlas/body.html")
        page.locator("#wi").filter(has_text="/ 165").wait_for()
        track = page.get_by_role("slider", name="Structure sections by physical position")
        level = page.locator("#wl")
        page.locator("#wo").select_option("ovaries")
        assert page.locator("#wcount").inner_text() == "Ovaries · 2 sections"
        level.press("Home")
        assert page.locator("#wfit").is_disabled()
        assert "outside this section" in (track.get_attribute("aria-valuetext") or "")
        track.tap(position={"x": 8, "y": 22})
        assert page.locator("#wi").inner_text() == "Section 80 / 165"
        assert page.locator("#wearlier").is_disabled()
        page.locator("#wfit").click()
        page.locator("#wr").fill("65")
        track.press("ArrowRight")
        assert track.get_attribute("aria-valuenow") == "81"
        assert page.locator("#wlater").is_disabled()
        assert page.locator("#wfit").get_attribute("aria-pressed") == "true"
        assert page.locator("#wr").input_value() == "65"
        track.press("ArrowRight")
        assert level.input_value() == "80"
        page.locator("#wnext").click()
        assert page.locator("#wi").inner_text() == "Section 82 / 165"
        assert page.locator("#wfit").is_disabled()
        page.locator("#wearlier").click()
        assert page.locator("#wstatus").inner_text() == "Selected · Ovaries"
        page.locator("#ws").select_option("male")
        assert track.get_attribute("aria-valuemax") == "182"
        assert page.locator("#wcount").inner_text() == "Heart · 10 sections"
        page.locator("#wo").select_option("optic")
        assert page.locator("#wcount").inner_text().endswith(" · 1 section")
        assert page.locator("#wearlier").is_disabled() and page.locator("#wlater").is_disabled()
        level.press("End")
        track.press("ArrowLeft")
        assert page.locator("#wi").inner_text() == "Section 10 / 182"
        for width in (320, 360, 768, 1280):
            page.set_viewport_size({"width": width, "height": 850})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    finally:
        page.close()


def test_reference_fragment_limits(public_page: Page, public_site_url: str) -> None:
    """Exercise both ends of each schema range with the real browser parser."""
    page = public_page
    url = public_site_url + "/human-holonomic-atlas/body.html"
    links = contract("sensory-section-link")
    for model, limit, count in (("female", 16664, 165), ("male", 18314, 182)):
        for height, index in ((0, 1), (limit, count)):
            fragment = f"#hra1/{model}/{height}"
            links.validate(fragment)
            page.goto(url + fragment)
            page.locator("#woriginText").filter(
                has_text=f"Original site height {height / 10:.1f} mm"
            ).wait_for()
            assert page.locator("#ws").input_value() == model
            assert page.locator("#wi").inner_text() == f"Section {index} / {count}"
        invalid = f"#hra1/{model}/{limit + 1}"
        assert not links.is_valid(invalid)
        page.goto(url + invalid)
        page.locator("#worigin").wait_for(state="hidden")
        assert page.locator("#wo").input_value() == "heart"


@pytest.mark.parametrize("width", [390, 1280])
def test_link_to_a_section_shows_it(public_page: Page, public_site_url: str, width: int) -> None:
    """A link to a section opens with that section on the screen."""
    page = public_page
    page.set_viewport_size({"width": width, "height": 844})
    url = public_site_url + "/human-holonomic-atlas/body.html"
    for fragment in ("#hra1/male/4000", "#structure/female/bladder"):
        page.goto("about:blank")
        page.goto(url + fragment)
        # The browser scrolls by whole pixels, so a part of one may stay outside.
        page.wait_for_function(
            """() => {
                const box = document.getElementById('wx').getBoundingClientRect();
                return document.getElementById('wi').textContent &&
                    box.top >= 0 && box.bottom < innerHeight + 1;
            }"""
        )
    page.goto("about:blank")
    page.goto(url)
    page.locator("#wi").filter(has_text="/ 165").wait_for()
    assert page.evaluate("scrollY") == 0


def test_reference_fragment_is_bounded(public_page: Page, public_site_url: str) -> None:
    """Unknown versions, scans and out-of-range coordinates must not select a plane."""
    page = public_page
    url = public_site_url + "/human-holonomic-atlas/body.html"
    for suffix in (
        "hra2/male/4000",
        "hra1/scan/1",
        "hra1/male/99999",
        "hra1/male/-1",
        "hra1/male/2/extra",
        "hra1/male/01",
        "hra1/female/%31",
        "hra1/male/1?id=x",
    ):
        page.goto("about:blank")
        assert not contract("sensory-section-link").is_valid("#" + suffix)
        page.goto(url + "#" + suffix)
        page.locator("#wi").filter(has_text="/ 165").wait_for()
        assert page.locator("#worigin").is_hidden()
        assert page.locator("#wo").input_value() == "heart"


def test_atlas_camera_laterality(public_page: Page, public_site_url: str) -> None:
    """Check the rendered anterior eye contours, independently of the camera labels."""
    page = public_page
    page.goto(public_site_url + "/human-holonomic-atlas/body.html")
    page.locator("#wi").filter(has_text="/ 165").wait_for()
    views = page.get_by_role("group", name="Anatomical camera")
    angle = page.locator("#wr")
    for model in ("female", "male"):
        page.locator("#ws").select_option(model)
        page.locator("#wo").select_option("eyes")
        assert page.locator("#wscale").inner_text() == "Scale bar · 100 mm"
        page.locator("#wfit").click()
        assert page.locator("#wscale").inner_text() == "Scale bar · 20 mm"
        page.locator("#wfit").click()
        assert page.locator("#wscale").inner_text() == "Scale bar · 100 mm"
        fixed = page.locator("#wx").evaluate("c => c.toDataURL()")
        for _ in range(2):
            for side, yaw in (("Right", 90), ("Left", -90), ("Back", 180), ("Front", 0)):
                button = views.get_by_role("button", name=side, exact=True)
                button.click()
                assert button.get_attribute("aria-pressed") == "true"
                assert angle.input_value() == str(yaw)
                assert angle.get_attribute("aria-valuetext") == f"{side} · {yaw}°"
                # In a right profile the anterior eye samples project to screen
                # right. From the front or back they straddle the midline.
                left, right = page.locator("#wb").evaluate(
                    """canvas => {
                      const {width} = canvas;
                      const pixels = canvas.getContext('2d').getImageData(0, 0, width, 80).data;
                      const counts = [0, 0];
                      for (let i = 0; i < pixels.length; i += 4) {
                        if (pixels[i+1] > 210 && pixels[i+2] > 220 && pixels[i+3] > 150)
                          counts[Number(i/4 % width >= width/2)]++;
                      }
                      return counts;
                    }"""
                )
                assert (left > 0, right > 0) == (side != "Right", side != "Left")
                assert page.locator("#wx").evaluate("c => c.toDataURL()") == fixed
            page.locator("#wdepth").click()
        angle.fill("-180")
        assert views.get_by_role("button", name="Back").get_attribute("aria-pressed") == "true"
        angle.fill("45")
        assert angle.get_attribute("aria-valuetext") == "Front right · 45°"
        assert views.locator('[aria-pressed="true"]').count() == 0


def test_reference_height_guides(public_page: Page, public_site_url: str) -> None:
    """The original plane stays pinned while the amber section and camera move."""
    page = public_page
    page.goto(public_site_url + "/human-holonomic-atlas/body.html#hra1/female/4252")
    page.locator("#woriginText").filter(has_text="pink triangles").wait_for()

    def markers() -> list[bool]:
        result: list[bool] = page.evaluate(
            """() => {
              function pink(id, x, y) {
                const canvas = document.getElementById(id);
                const [r,g,b] = canvas.getContext('2d').getImageData(x,y,1,1).data;
                return r === 255 && g === 159 && b === 207;
              }
              // 425.2 mm from the top on the reference with sections from 10 to 1,650 mm.
              return [pink('wb', 2, 164), pink('wb', 417, 164), pink('wtrack', 362, 91)];
            }"""
        )
        return result

    assert markers() == [True] * 3
    page.locator("#wl").press("End")
    page.locator('#wviews [data-yaw="90"]').click()
    assert markers() == [True] * 3
    page.locator("#ws").select_option("male")
    assert markers() == [False] * 3
    page.locator("#wreturn").click()
    assert markers() == [True] * 3
    page.evaluate("location.hash='hra1/female/9'")
    page.locator("#woriginText").filter(has_text="0.9 mm").wait_for()
    # The full base of the marker fits even before the first sampled plane.
    assert page.locator("#wtrack").evaluate(
        """canvas => {
          const data = canvas.getContext('2d').getImageData(0, 95, 32, 1).data;
          return [1, 30].every(x => data[x*4] === 255 && data[x*4+2] === 207);
        }"""
    )
    page.evaluate("location.hash='hra1/scan/4252'")
    page.locator("#worigin").wait_for(state="hidden")
    assert markers() == [False] * 3


def test_reference_history(public_page: Page, public_site_url: str) -> None:
    """Follow links in an open atlas and compare heights only within one reference."""
    page = public_page
    page.goto(public_site_url + "/human-holonomic-atlas/body.html#hra1/female/4252")
    readout = page.locator("#wd")
    readout.filter(has_text="4.8 mm below site").wait_for()
    page.locator("#wnext").click()
    assert readout.inner_text() == "440 mm · 14.8 mm below site"
    page.locator("#ws").select_option("male")
    assert "Different reference" in readout.inner_text()
    page.locator("#wreturn").click()
    assert page.locator("#ws").input_value() == "female"
    assert (
        page.locator("#wl").get_attribute("aria-valuetext")
        == "Section 43 / 165 · " + readout.inner_text()
    )
    page.evaluate("location.hash='hra1/male/4451'")
    readout.filter(has_text="4.9 mm below site").wait_for()
    assert page.locator("#wi").inner_text() == "Section 45 / 182"
    page.go_back()
    readout.filter(has_text="4.8 mm below site").wait_for()
    page.go_forward()
    readout.filter(has_text="4.9 mm below site").wait_for()
    page.evaluate("location.hash='hra1/male/4500'")
    readout.filter(has_text="At site height").wait_for()
    page.evaluate("location.hash='hra1/male/99999'")
    page.locator("#worigin").wait_for(state="hidden")
    assert page.locator("#woriginText").text_content() == ""
    assert page.locator("#wo").input_value() == "heart"
    assert page.locator("#ws").input_value() == "female"
    assert "site" not in readout.inner_text()


def test_projection_after_switching_reference(public_page: Page, public_site_url: str) -> None:
    """A tall reference must leave no pixels behind on returning to a shorter one."""
    page = public_page
    url = public_site_url + "/human-holonomic-atlas/body.html#structure/"
    page.goto(url + "female/uterus")
    page.wait_for_function("document.querySelector('#wo').value === 'uterus'")
    canvas = page.locator("#wb")
    front = canvas.evaluate("c=>c.toDataURL()")
    page.goto(url + "male/kidneys")
    page.wait_for_function("document.querySelector('#wo').value === 'kidneys'")
    assert canvas.evaluate("c=>c.toDataURL()") != front
    page.goto(url + "female/uterus")
    page.wait_for_function("document.querySelector('#wo').value === 'uterus'")
    assert canvas.evaluate("c=>c.toDataURL()") == front
