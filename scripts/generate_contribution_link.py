"""Render the contribution activity link as Space Grotesk outlines."""
from math import ceil

from generate_profile import ROOT, SVG, THEMES, Typeface

TEXT = "View contribution activity on GitHub"
SIZE = 16
WEIGHT = 500
ORANGE = "#F7931E"


def main():
    assets = ROOT / "assets"
    font = Typeface(assets / "fonts/space-grotesk/SpaceGrotesk.ttf", weights=(WEIGHT,))
    advance = sum(font.glyph(char, WEIGHT)[2] for char in TEXT)
    text_width = ceil(advance * SIZE / font.units)
    svg = SVG(23, THEMES["dark"], font, TEXT, "", width=text_width + 20)
    svg.label(0, 16, TEXT, SIZE, color=ORANGE, weight=WEIGHT)
    svg.line(0, 20, text_width, 20, ORANGE, .65)
    svg.add(f'<path d="M0 10L8 2M2 2H8V8" transform="translate({text_width + 8} 4)" '
            f'fill="none" stroke="{ORANGE}" stroke-width="1.2" stroke-linecap="round" '
            'stroke-linejoin="round"/>')
    (assets / "contribution-activity-link.svg").write_text(svg.finish(), encoding="utf-8")


if __name__ == "__main__":
    main()
