"""Regenerate the static README heading images with the dashboard's Fira Code."""
from math import ceil

from generate_profile import ROOT, SVG, THEMES, Typeface

# GitHub’s native layout plus this optical inset gives an approximately 64 px gap.
SECTION_INSET = 27

HEADINGS = {
    "about-me": "About Me",
    "socials": "Socials",
    "technical-stack": "Technical Stack",
    "github-statistics": "GitHub Statistics",
    "contribution-activity": "Contribution Activity",
}


def main():
    font = Typeface(ROOT / "assets/fonts/FiraCode.ttf")
    out = ROOT / "assets/headings"
    out.mkdir(exist_ok=True)
    size = 24
    for slug, text in HEADINGS.items():
        width = ceil(sum(font.glyph(char, 600)[2] for char in text) * size / font.units) + 2
        for name, theme in THEMES.items():
            svg = SVG(32 + SECTION_INSET, theme, font, text, "", width=width)
            svg.label(0, 24 + SECTION_INSET, text, size, weight=600)
            (out / f"{slug}-{name}.svg").write_text(svg.finish(), encoding="utf-8")


if __name__ == "__main__":
    main()
