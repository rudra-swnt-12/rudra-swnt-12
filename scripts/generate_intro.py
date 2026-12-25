"""Render the local greeting and accessible Fira Code About Me images."""
from html import unescape
import re
from textwrap import wrap

from generate_profile import (
    EXTENDED_CONTRIBUTION_WIDTH, ROOT, SVG, THEMES, Typeface, WIDE_CONTRIBUTION_WIDTH,
)

GREETING = "Hello, I'm Rudra Sawant"
SUBHEADING = "Never quite done."
ORANGE = "#F7931E"
# Native GitHub Markdown indents list content by 2em (32 px).
ABOUT_LIST_INDENT = 32
ABOUT_LAYOUTS = {
    "wide": (590, 15.5),
    "narrow": (320, 15),
    "aligned": (WIDE_CONTRIBUTION_WIDTH - ABOUT_LIST_INDENT, 15.5),
    "extended": (EXTENDED_CONTRIBUTION_WIDTH - ABOUT_LIST_INDENT, 15.5),
}
LOOP_SECONDS = 7.2


def animation_styles():
    rules = ['.noise { opacity: 0; }', '@media (prefers-reduced-motion: no-preference) {']
    for i, char in enumerate(GREETING):
        if char == " ":
            continue
        # Each character changes twice, then holds until the shared reset.
        shift = (.24 + 1.31 * i / (len(GREETING) - 1)) / LOOP_SECONDS * 100
        resolved = shift + .24 / LOOP_SECONDS * 100
        for kind, frames in (
            ("letter", f"0% {{ opacity: 0 }} {resolved:.3f}%, 100% {{ opacity: 1 }}"),
            ("noise-first", f"0% {{ opacity: .46 }} {shift:.3f}%, 100% {{ opacity: 0 }}"),
            ("noise-second", f"0%, 100% {{ opacity: 0 }} {shift:.3f}% {{ opacity: .55 }} {resolved:.3f}% {{ opacity: 0 }}"),
        ):
            animation = f"{kind}-{i}"
            rules.append(f".{animation} {{ animation: {animation} {LOOP_SECONDS}s step-end infinite; }}")
            rules.append(f"@keyframes {animation} {{ {frames} }}")
    rules.extend([
        ".cursor { animation: cursor 1.2s ease-in-out infinite alternate; }",
        "@keyframes cursor { from { opacity: .28; } to { opacity: .85; } }",
        "}",
    ])
    return "<style>" + "\n".join(rules) + "</style>"


def greeting_svg(font, theme, animated=True):
    size = 28
    advance = font.glyph("H", 600)[2] * size / font.units
    cursor_x = len(GREETING) * advance + 3
    svg = SVG(69, theme, font, GREETING, SUBHEADING, width=int(cursor_x + 8))
    if animated:
        svg.add(animation_styles())
        noise = "01+*#%?<>"
        for i, char in enumerate(GREETING):
            if char == " ":
                continue
            x = i * advance
            for kind, glyph in (
                ("letter", char),
                ("noise-first", noise[i % len(noise)]),
                ("noise-second", noise[(i + 4) % len(noise)]),
            ):
                fallback = "" if kind == "letter" else " noise"
                svg.add(f'<g class="{kind}-{i}{fallback}">')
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
