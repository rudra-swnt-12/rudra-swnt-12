"""Render the local greeting and accessible Fira Code About Me images."""
from html import unescape
import re
from textwrap import wrap

from generate_profile import ROOT, SVG, THEMES, Typeface

GREETING = "Hello, I'm Rudra Sawant"
SUBHEADING = "Never quite done."
ORANGE = "#F7931E"
ABOUT_LAYOUTS = {"wide": (590, 15.5), "narrow": (320, 15)}
ANIMATION = """
<style>
  .noise { opacity: 0; }
  @media (prefers-reduced-motion: no-preference) {
    .letter { animation: resolve .24s step-end var(--delay) both; }
    .noise-first { animation: noise-first .24s step-end var(--delay) both; }
    .noise-second { animation: noise-second .24s step-end var(--delay) both; }
    .cursor { animation: cursor 1.2s ease-in-out 1.82s infinite alternate both; }
  }
  @keyframes resolve { from { opacity: 0; } to { opacity: 1; } }
  @keyframes noise-first { 0% { opacity: .46; } 45%, 100% { opacity: 0; } }
  @keyframes noise-second { 0%, 100% { opacity: 0; } 45% { opacity: .55; } }
  @keyframes cursor { from { opacity: .28; } to { opacity: .85; } }
</style>
"""


def greeting_svg(font, theme, animated=True):
    size = 28
    advance = font.glyph("H", 600)[2] * size / font.units
    cursor_x = len(GREETING) * advance + 3
    svg = SVG(69, theme, font, GREETING, SUBHEADING, width=int(cursor_x + 8))
    if animated:
        svg.add(ANIMATION)
        noise = "01+*#%?<>"
        for i, char in enumerate(GREETING):
            if char == " ":
                continue
            x = i * advance
            delay = .16 + 1.39 * i / (len(GREETING) - 1)
            for kind, glyph in (
                ("letter", char),
                ("noise noise-first", noise[i % len(noise)]),
                ("noise noise-second", noise[(i + 4) % len(noise)]),
            ):
                svg.add(f'<g class="{kind}" style="--delay:{delay:.3f}s">')
                svg.label(x, 31, glyph, size, ORANGE, 600)
                svg.add("</g>")
    else:
        svg.label(0, 31, GREETING, size, ORANGE, 600)
    svg.add(f'<rect class="cursor" x="{cursor_x:.2f}" y="9" width="1.5" height="25" fill="{ORANGE}" opacity=".55"/>')
    svg.label(0, 56, SUBHEADING, 16, theme["muted"])
    return svg.finish()


def bullet_svg(font, theme, text, width, size):
    advance = font.glyph("M", 400)[2] * size / font.units
    lines = wrap(text, width=int((width - 3) / advance), break_long_words=False, break_on_hyphens=False)
    svg = SVG(23 * len(lines), theme, font, text, "", width=width)
    for i, line in enumerate(lines):
        svg.label(0, 16 + 23 * i, line, size)
    return svg.finish()


def main():
    out = ROOT / "assets/intro"
    out.mkdir(exist_ok=True)
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    about = readme.split('alt="About Me"', 1)[1].split("<br>", 1)[0]
    bullets = re.findall(r'<img src="\./assets/intro/about-\d+-dark-wide\.svg" alt="([^"]+)"', about)
    if not bullets:
        raise ValueError("No About Me image alternatives found in README")
    font = Typeface(ROOT / "assets/fonts/FiraCode.ttf")
    for name, theme in THEMES.items():
        (out / f"greeting-{name}.svg").write_text(greeting_svg(font, theme), encoding="utf-8")
        (out / f"greeting-{name}-static.svg").write_text(
            greeting_svg(font, theme, animated=False), encoding="utf-8"
        )
        for i, bullet in enumerate(bullets, 1):
            for layout, (width, size) in ABOUT_LAYOUTS.items():
                path = out / f"about-{i}-{name}-{layout}.svg"
                path.write_text(bullet_svg(font, theme, unescape(bullet), width, size), encoding="utf-8")


if __name__ == "__main__":
    main()
