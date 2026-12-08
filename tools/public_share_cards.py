# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Static share images for individual public documents
"""Render readable 1200 × 630 social cards using the published page and phase plan."""

import re
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup
from PIL import Image, ImageDraw, ImageFont

BASE_URL = "https://fluctara.com"
WIDTH = 1200
HEIGHT = 630
MARGIN = 74


def wrap_lines(text: str, font: ImageFont.FreeTypeFont, width: int) -> list[str]:
    """Wrap measured text without splitting words unless a token exceeds the line."""
    lines: list[str] = []
    line = ""
    for word in text.split():
        candidate = f"{line} {word}" if line else word
        if line and font.getlength(candidate) > width:
            lines.append(line)
            line = ""
        for char in " " + word if line else word:
            if line and font.getlength(line + char) > width:
                lines.append(line)
                line = ""
            line += char
    if line:
        lines.append(line)
    return lines


CJK_FACES = {"ja": 0, "zh-Hans": 2}  # JP and SC faces in the Noto Sans CJK collection.
CJK_OPEN = "「『（【《〈“‘"
CJK_CLOSE = "、。，．！？：；）」』】》〉”’々ーぁぃぅぇぉっゃゅょァィゥェォッャュョ"


def card_font(language: str, size: int) -> ImageFont.FreeTypeFont:
    """Select the appropriate font face for the language of a share card."""
    if language in CJK_FACES:
        return ImageFont.truetype("NotoSansCJK-Regular.ttc", size, index=CJK_FACES[language])
    return ImageFont.truetype("DejaVuSans.ttf", size)


def wrap_cjk(text: str, font: ImageFont.FreeTypeFont, width: int) -> list[str]:
    """Use ideographic line breaks and keep punctuation with its neighbouring text."""
    units: list[str] = []
    prefix = ""
    for token in re.findall(r"[A-Za-zÀ-ž0-9_%./:+-]+|.", text):
        if token in CJK_OPEN:
            prefix += token
        elif token in CJK_CLOSE and units:
            units[-1] += token
        else:
            units.append(prefix + token)
            prefix = ""
    if prefix:
        units.append(prefix)
    lines: list[str] = []
    line = ""
    for unit in units:
        if line and font.getlength(line + unit) > width:
            lines.append(line.rstrip())
            line = ""
        if not line and font.getlength(unit) > width:
            wrapped = wrap_lines(unit, font, width)
            lines.extend(wrapped[:-1])
            line = wrapped[-1]
        else:
            line = (line + unit).lstrip()
    if line:
        lines.append(line.rstrip())
    return lines


def draw_card(
    target: Path, title: str, description: str, minutes: list[int], language: str
) -> None:
    """Render a 1200 by 630 card with the page title, summary and optional phase lengths."""
    image = Image.new("RGB", (WIDTH, HEIGHT), "#081317")
    pen = ImageDraw.Draw(image)
    pen.rectangle((0, 0, WIDTH, 8), fill="#66dce7")
    wrap = wrap_cjk if language in CJK_FACES else wrap_lines
    label = card_font(language, 23)
    pen.text((MARGIN, 58), "FLUCTARA", font=label, fill="#66dce7")
    pen.text((WIDTH - MARGIN, 58), language.upper(), anchor="ra", font=label, fill="#adc1c4")
    available = WIDTH - 2 * MARGIN
    for size in range(62, 27, -2):
        title_font = card_font(language, size)
        body_font = card_font(language, max(22, size // 2))
        headline = wrap(title, title_font, available)
        body = wrap(description, body_font, available)
        if len(headline) * (size + 8) + len(body) * (body_font.size + 9) <= 355:
            break
    y = 120.0
    for line in headline:
        pen.text((MARGIN, y), line, font=title_font, fill="#eef6f6")
        y += size + 8
    y += 18
    for line in body:
        pen.text((MARGIN, y), line, font=body_font, fill="#c1d3d6")
        y += body_font.size + 9
    if minutes:
        cumulative = 0
        for i, duration in enumerate(minutes):
            x = MARGIN + round(available * cumulative / sum(minutes))
            cumulative += duration
            end = MARGIN + round(available * cumulative / sum(minutes))
            pen.rectangle((x, 528, end - 3, 541), fill=("#40818c", "#66dce7", "#8fa9ae")[i % 3])
        pen.text((MARGIN, 554), "0 min", font=label, fill="#c1d3d6")
        pen.text(
            (WIDTH - MARGIN, 554), f"{sum(minutes)} min", font=label, anchor="ra", fill="#c1d3d6"
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    image.save(target, "PNG", optimize=False)


def card_path(route: str, lang: str) -> Path:
    """Map a route and edition to a stable image location inside the artifact."""
    slug = route.strip("/").replace("/", "--").replace(".", "-") or "home"
    return Path("assets/cards") / (lang or "en") / (slug + ".png")


def attach_card(
    doc: BeautifulSoup, route: str, lang: str, stage: Path, phases: dict[str, Any]
) -> None:
    """Render a card from the page and attach its URL and description to sharing metadata."""
    h1 = doc.find("h1")
    description = doc.select_one('meta[property="og:description"]')
    if not h1 or not description:
        return
    relative = card_path(route, lang)
    segments = route.strip("/").split("/")
    durations = []
    if len(segments) == 2 and segments[0] == "programmes":
        durations = [
            int(p["duration_minutes"]) for p in phases.get(segments[1], {}).get("phases", [])
        ]
    title = h1.get_text(" ", strip=True)
    summary = str(description["content"])
    draw_card(stage / relative, title, summary, durations, lang or "en")
    for tag in doc.select('meta[property="og:image"],meta[name="twitter:image"]'):
        tag["content"] = BASE_URL + "/" + relative.as_posix()
    for tag in doc.select('meta[property="og:image:alt"],meta[name="twitter:image:alt"]'):
        tag["content"] = title + ". " + summary
