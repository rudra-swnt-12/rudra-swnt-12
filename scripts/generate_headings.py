"""Regenerate the static README heading images with the dashboard's Fira Code."""
from math import ceil

from generate_profile import ROOT, SVG, THEMES, Typeface

HEADINGS = {
    "introduction": "Introduction",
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
    size = 22
    for slug, text in HEADINGS.items():
        width = ceil(sum(font.glyph(char, 600)[2] for char in text) * size / font.units) + 2
        for name, theme in THEMES.items():
            svg = SVG(30, theme, font, text, "", width=width)
            svg.label(0, 22, text, size, weight=600)
            (out / f"{slug}-{name}.svg").write_text(svg.finish(), encoding="utf-8")


if __name__ == "__main__":
    main()
