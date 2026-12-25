"""Render the curated Technical Stack as borderless rows of compact badges."""
from math import ceil
from xml.etree import ElementTree

from generate_badges import BADGES, ICON_SIZE, PALETTES, draw_icon
from generate_profile import (
    EXTENDED_CONTRIBUTION_WIDTH, ROOT, SVG, THEMES, Typeface,
    WIDE_CONTRIBUTION_WIDTH, WIDTH, section_canvas_height, text_width,
)

CATEGORIES = (
    ("Languages:", ("python", "cplusplus", "typescript")),
    ("AI / ML:", ("pytorch", "tensorflow", "scikitlearn", "opencv", "langgraph", "modelcontextprotocol")),
    ("Backend & Infra:", ("fastapi", "docker", "apachekafka", "postgresql", "milvus", "nvidia")),
    ("Development:", ("nextdotjs", "react", "tailwindcss", "git", "github")),
)
MOBILE_CATEGORIES = (
    ("Languages:", ("python", "cplusplus", "typescript")),
    ("AI / ML:", ("pytorch", "opencv", "langgraph", "modelcontextprotocol")),
    ("Engineering:", ("fastapi", "docker", "apachekafka")),
)
TECHNOLOGIES = {**BADGES, "typescript": ("TypeScript", "typescript")}
WIDTHS = {"narrow": 308, "wide": WIDTH, "aligned": WIDE_CONTRIBUTION_WIDTH,
          "extended": EXTENDED_CONTRIBUTION_WIDTH}
BADGE_HEIGHT = 25
BADGE_GAP = 5
ROW_GAP = 14
LABEL_SIZE = 16
BADGE_TEXT_SIZE = 13
BADGE_TEXT_X = 24
BADGE_RIGHT_PAD = 6


def description(categories=CATEGORIES):
    return "; ".join(f"{label} " + ", ".join(TECHNOLOGIES[key][0] for key in keys)
                     for label, keys in categories)


def placements(width, font, label_font):
    badge_start = ceil(max(text_width(label_font, label, LABEL_SIZE, 500)
                           for label, _ in CATEGORIES)) + 14
    y = 0
    labels = []
    badges = []
    for category, keys in CATEGORIES:
        labels.append((category, y))
        x = badge_start
        for key in keys:
            name, icon = TECHNOLOGIES[key]
            badge_width = BADGE_TEXT_X + ceil(text_width(font, name, BADGE_TEXT_SIZE)) + BADGE_RIGHT_PAD
            if x > badge_start and x + badge_width > width:
                x = badge_start
                y += BADGE_HEIGHT + BADGE_GAP
            if x + badge_width > width:
                raise ValueError(f"{name} cannot fit the {width}px toolkit layout")
            badges.append((name, icon, x, y, badge_width))
            x += badge_width + BADGE_GAP
        y += BADGE_HEIGHT + ROW_GAP
    return y - ROW_GAP, labels, badges


def mobile_toolkit(width, font, label_font, theme, palette, assets):
    labels = []
    entries = []
    y = 0
    for category, keys in MOBILE_CATEGORIES:
        labels.append((category, y + 15))
        y += 26
        items = [(name, icon, 20 + ceil(text_width(font, name, BADGE_TEXT_SIZE)))
                 for name, icon in (TECHNOLOGIES[key] for key in keys)]
        # Use up to 3 px more space without wrapping a group that already fits.
        gap = min(12, max(9, (width - sum(item[2] for item in items)) // (len(items) - 1)))
        x = 0
        for name, icon, item_width in items:
            if x and x + item_width > width:
                x = 0
                y += 21
            entries.append((name, icon, x, y))
            x += item_width + gap
        y += 30

    height = section_canvas_height(entries[-1][3] + ICON_SIZE + 1)
    svg = SVG(height, theme, label_font, "Technical Stack", description(MOBILE_CATEGORIES), width=width)
    for label, baseline in labels:
        svg.label(0, baseline, label, LABEL_SIZE, weight=500)
    svg.font = font
    for label, icon, x, y in entries:
        draw_icon(svg, ElementTree.parse(assets / f"icons/{icon}.svg").getroot(),
                  palette, x=x, y=y + 1)
        svg.label(x + 20, y + 13, label, BADGE_TEXT_SIZE)
    return svg.finish()


def main():
    assets = ROOT / "assets"
    font = Typeface(assets / "fonts/FiraCode.ttf")
    label_font = Typeface(assets / "fonts/space-grotesk/SpaceGrotesk.ttf", weights=(500,))
    for variant, width in WIDTHS.items():
        if variant == "narrow":
            for name, theme in THEMES.items():
                (assets / f"toolkit-{name}-{variant}.svg").write_text(
                    mobile_toolkit(width, font, label_font, theme, PALETTES[name], assets),
                    encoding="utf-8",
                )
            continue
        height, labels, badges = placements(width, font, label_font)
        for name, theme in THEMES.items():
            palette = PALETTES[name]
            svg = SVG(section_canvas_height(height), theme, label_font, "Technical Stack", description(), width=width)
            for label, y in labels:
                svg.label(0, y + 18, label, LABEL_SIZE, weight=500)
            svg.font = font
            for label, icon, x, y, badge_width in badges:
                svg.rect(x + .5, y + .5, badge_width - 1, BADGE_HEIGHT - 1,
                         palette["fill"], 4, palette["border"])
                draw_icon(svg, ElementTree.parse(assets / f"icons/{icon}.svg").getroot(),
                          palette, x=x + 7, y=y + 5)
                svg.label(x + BADGE_TEXT_X, y + 17, label, BADGE_TEXT_SIZE)
            (assets / f"toolkit-{name}-{variant}.svg").write_text(svg.finish(), encoding="utf-8")


if __name__ == "__main__":
    main()
