"""Render static, theme-aware technology badges using the checked-in icons."""
from math import ceil
from xml.etree import ElementTree

from generate_profile import ROOT, SVG, THEMES, Typeface

BADGES = {
    "python": ("Python", "python"),
    "cplusplus": ("C++", "cplusplus"),
    "gnubash": ("Bash", "gnubash"),
    "markdown": ("Markdown", "markdown"),
    "pytorch": ("PyTorch", "pytorch"),
    "tensorflow": ("TensorFlow", "tensorflow"),
    "scikitlearn": ("scikit-learn", "scikitlearn"),
    "opencv": ("OpenCV", "opencv"),
    "numpy": ("NumPy", "numpy"),
    "pandas": ("Pandas", "pandas"),
    "keras": ("Keras", "keras"),
    "scipy": ("SciPy", "scipy"),
    "matplotlib": ("Matplotlib", "matplotlib"),
    "plotly": ("Plotly", "plotly"),
    "langgraph": ("LangGraph", "langgraph"),
    "modelcontextprotocol": ("MCP", "modelcontextprotocol"),
    "fastapi": ("FastAPI", "fastapi"),
    "flask": ("Flask", "flask"),
    "postgresql": ("PostgreSQL", "postgresql"),
    "pgvector": ("pgvector", "postgresql"),
    "milvus": ("Milvus", "milvus"),
    "sqlite": ("SQLite", "sqlite"),
    "mongodb": ("MongoDB", "mongodb"),
    "docker": ("Docker", "docker"),
    "kubernetes": ("Kubernetes", "kubernetes"),
    "apachekafka": ("Apache Kafka", "apachekafka"),
    "nvidia": ("NVIDIA Triton", "nvidia"),
    "mlflow": ("MLflow", "mlflow"),
    "githubactions": ("GitHub Actions", "githubactions"),
    "nextdotjs": ("Next.js", "nextdotjs"),
    "react": ("React", "react"),
    "tailwindcss": ("Tailwind CSS", "tailwindcss"),
    "git": ("Git", "git"),
    "github": ("GitHub", "github"),
}
PALETTES = {
    "dark": {"fill": "#161B22", "border": "#30363D", "ink": "#F7931E"},
    "light": {"fill": "#F6F8FA", "border": "#D0D7DE", "ink": "#A94F00"},
}
HEIGHT = 32
ICON_SIZE = 15
LABEL_SIZE = 13
LABEL_X = 28


def draw_icon(svg, icon_source, palette, *, x=8, y=7):
    # Matplotlib has layered geometry. Preserve contrast while toning it orange.
    ink = palette["ink"]
    for element in icon_source.iter():
        element.tag = element.tag.split("}")[-1]
        fill = element.get("fill")
        if fill and fill != "none":
            element.set("fill", palette["fill"] if fill == "#fff" else ink)
        if "stroke" in element.attrib:
            element.set("stroke", ink)
    icon_source.attrib.update(x=str(x), y=str(y), width=str(ICON_SIZE), height=str(ICON_SIZE))
    svg.add(ElementTree.tostring(icon_source, encoding="unicode"))


def main():
    assets = ROOT / "assets"
    font = Typeface(assets / "fonts/FiraCode.ttf")
    output = assets / "badges"
    output.mkdir(exist_ok=True)
    for slug, (label, icon) in BADGES.items():
        advance = sum(font.glyph(char, 400)[2] for char in label)
        width = LABEL_X + ceil(advance * LABEL_SIZE / font.units) + 9
        for theme_name, theme in THEMES.items():
            palette = PALETTES[theme_name]
            svg = SVG(HEIGHT, theme, font, label, "", width=width)
            svg.rect(0.5, 2.5, width - 1, 24, palette["fill"], 4, palette["border"])
            draw_icon(svg, ElementTree.parse(assets / f"icons/{icon}.svg").getroot(), palette)
            svg.label(LABEL_X, 18.8, label, LABEL_SIZE)
            (output / f"{slug}-{theme_name}.svg").write_text(svg.finish(), encoding="utf-8")


if __name__ == "__main__":
    main()
