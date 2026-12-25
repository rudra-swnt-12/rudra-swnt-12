"""Render only the six Space Grotesk Technical Stack category labels."""
from math import ceil

from generate_profile import ROOT, SVG, THEMES, Typeface

LABELS = (
    ("languages", "Languages & scripting"),
    ("machine-learning", "Machine learning"),
    ("agents", "Agents"),
    ("apis-data", "APIs & data"),
    ("infrastructure", "Infrastructure"),
    ("web-tooling", "Web & tooling"),
)
SIZE = 16
WEIGHT = 500
LETTER_SPACING = 0.2


def main():
    assets = ROOT / "assets"
    font = Typeface(assets / "fonts/space-grotesk/SpaceGrotesk.ttf", weights=(WEIGHT,))
    out = assets / "stack-labels"
    out.mkdir(exist_ok=True)
    for slug, text in LABELS:
        advance = sum(font.glyph(char, WEIGHT)[2] for char in text)
        width = ceil(advance * SIZE / font.units + (len(text) - 1) * LETTER_SPACING) + 1
        for name, theme in THEMES.items():
            svg = SVG(20, theme, font, text, "", width=width)
            svg.label(0, 15, text, SIZE, weight=WEIGHT, letter_spacing=LETTER_SPACING)
            (out / f"{slug}-{name}.svg").write_text(svg.finish(), encoding="utf-8")


if __name__ == "__main__":
    main()
