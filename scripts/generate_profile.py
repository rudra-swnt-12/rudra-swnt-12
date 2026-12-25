#!/usr/bin/env python3
"""Generate portable, repository-hosted GitHub profile SVGs.

Run normally with a GitHub Actions GITHUB_TOKEN, or use --demo/--placeholder
for explicitly labelled, offline design previews. Existing assets are not
replaced when fetching or rendering fails.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import tempfile
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from xml.etree import ElementTree
from xml.sax.saxutils import escape

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parents[1]
WIDTH = 900
ONE_DAY = timedelta(days=1)
THEMES = {
    "dark": {
        "bg": "#0D1117", "panel": "#161B22", "panel2": "#1C2128",
        "border": "#30363D", "text": "#E6EDF3", "muted": "#9DA7B3",
        "accent": "#F7931E", "accent_bg": "#2B2015",
        "levels": ["#21262D", "#633C19", "#A85B13", "#D97706", "#F7931E"],
    },
    "light": {
        "bg": "#FFFFFF", "panel": "#F6F8FA", "panel2": "#EAEEF2",
        "border": "#D0D7DE", "text": "#24292F", "muted": "#57606A",
        "accent": "#A94F00", "accent_bg": "#FFF0DB",
        "levels": ["#EAEFF4", "#FBE1B7", "#F5B968", "#E58220", "#B35A08"],
    },
}

USER_QUERY = """
query Profile($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    login
    pullRequests(first: 1) { totalCount }
    merged: pullRequests(first: 1, states: [MERGED]) { totalCount }
    issues(first: 1) { totalCount }
    repositoriesContributedTo(first: 1, includeUserRepositories: false,
      privacy: PUBLIC, contributionTypes: [COMMIT, ISSUE, PULL_REQUEST, REPOSITORY]) { totalCount }
    contributionsCollection(from: $from, to: $to) {
      totalCommitContributions
      contributionCalendar {
        totalContributions
        weeks { contributionDays { date contributionCount contributionLevel } }
      }
    }
  }
}
"""
REPOS_QUERY = """
query Repositories($login: String!, $cursor: String) {
  user(login: $login) {
    repositories(first: 25, after: $cursor, ownerAffiliations: [OWNER],
      privacy: PUBLIC, isFork: false) {
      pageInfo { hasNextPage endCursor }
      nodes {
        name stargazerCount
        languages(first: 100, orderBy: {field: SIZE, direction: DESC}) {
          pageInfo { hasNextPage endCursor }
          edges { size node { name } }
        }
      }
    }
  }
}
"""
LANGUAGES_QUERY = """
query RepositoryLanguages($login: String!, $repo: String!, $cursor: String) {
  repository(owner: $login, name: $repo) {
    languages(first: 100, after: $cursor, orderBy: {field: SIZE, direction: DESC}) {
      pageInfo { hasNextPage endCursor }
      edges { size node { name } }
    }
  }
}
"""
LEVELS = {"NONE": 0, "FIRST_QUARTILE": 1, "SECOND_QUARTILE": 2,
          "THIRD_QUARTILE": 3, "FOURTH_QUARTILE": 4}


def github_query(token: str, query: str, variables: dict) -> dict:
    body = json.dumps({"query": query, "variables": variables}).encode()
    request = Request("https://api.github.com/graphql", data=body, method="POST",
                      headers={"Authorization": f"Bearer {token}",
                               "Content-Type": "application/json",
                               "User-Agent": "profile-dashboard"})
    for attempt in range(3):
        try:
            with urlopen(request, timeout=45) as response:
                payload = json.load(response)
            if payload.get("errors") or not payload.get("data"):
                raise RuntimeError("GitHub GraphQL returned errors; assets were not updated: "
                                   + json.dumps(payload.get("errors", []))[:1000])
            return payload["data"]
        except HTTPError as exc:
            if exc.code not in (429, 500, 502, 503, 504) or attempt == 2:
                raise RuntimeError(f"GitHub API HTTP {exc.code}") from exc
        except (URLError, TimeoutError) as exc:
            if attempt == 2:
                raise RuntimeError("GitHub API connection failed") from exc
        time.sleep(2 ** attempt)
    raise RuntimeError("GitHub API unavailable")


@dataclass(frozen=True)
class Snapshot:
    start: date
    end: date
    days: dict[date, int]
    levels: dict[date, int]
    stars: int | None
    commits: int | None
    prs: int | None
    merged: int | None
    issues: int | None
    repositories: int | None
    languages: dict[str, int]
    mode: str = "live"

    @property
    def total(self) -> int:
        return sum(self.days.values())

    @property
    def active(self) -> int:
        return sum(value > 0 for value in self.days.values())


def date_range(start: date, end: date):
    for n in range((end - start).days + 1):
        yield start + timedelta(days=n)


def streaks(days: dict[date, int], start: date, end: date) -> tuple[int, int]:
    """Calendar streaks within the displayed window; today may still be open."""
    longest = run = 0
    for day in date_range(start, end):
        run = run + 1 if days.get(day, 0) else 0
        longest = max(longest, run)
    current_day = end if days.get(end, 0) else end - ONE_DAY
    current = 0
    while current_day >= start and days.get(current_day, 0):
        current += 1
        current_day -= ONE_DAY
    return current, longest


def parse_calendar(calendar: dict, start: date, end: date) -> tuple[dict, dict]:
    days, levels = {}, {}
    for week in calendar["weeks"]:
        for item in week["contributionDays"]:
            day = date.fromisoformat(item["date"])
            if start <= day <= end:
                count = int(item["contributionCount"])
                if count < 0:
                    raise ValueError("Invalid negative contribution count")
                if day in days:
                    raise ValueError("Duplicate contribution date")
                days[day] = count
                levels[day] = LEVELS[item["contributionLevel"]]
    # Never mistake a truncated/malformed API result for a run of inactive days.
    expected = set(date_range(start, end))
    if set(days) != expected:
        raise ValueError(f"Incomplete contribution calendar: {len(days)}/{len(expected)} days")
    if sum(days.values()) != int(calendar["totalContributions"]):
        raise ValueError("Contribution calendar total does not match daily counts")
    return days, levels


def fetch_snapshot(login: str, token: str, query: Callable | None = None,
                   now: datetime | None = None) -> Snapshot:
    run = query or (lambda q, v: github_query(token, q, v))
    now = now or datetime.now(timezone.utc)
    end = now.date()
    start = end - timedelta(days=364)
    beginning = datetime.combine(start, datetime.min.time(), tzinfo=timezone.utc)
    profile = run(USER_QUERY, {"login": login, "from": beginning.isoformat(),
                              "to": now.isoformat()})["user"]
    if not profile:
        raise ValueError("GitHub user was not found")
    contributions = profile["contributionsCollection"]
    days, levels = parse_calendar(contributions["contributionCalendar"], start, end)
    stars = 0
    languages: dict[str, int] = {}
    cursor = None
    seen = set()
    while True:
        result = run(REPOS_QUERY, {"login": login, "cursor": cursor})["user"]["repositories"]
        for repo in result["nodes"]:
            stars += repo["stargazerCount"]
            # The auto-generated profile repo should not inflate language usage.
            if repo["name"].lower() == login.lower():
                continue
            connection = repo["languages"]
            lang_cursors = set()
            while True:
                for edge in connection["edges"]:
                    size = int(edge["size"])
                    if size < 0:
                        raise ValueError("Invalid language size")
                    name = edge["node"]["name"]
                    languages[name] = languages.get(name, 0) + size
                if not connection["pageInfo"]["hasNextPage"]:
                    break
                next_cursor = connection["pageInfo"]["endCursor"]
                if not next_cursor or next_cursor in lang_cursors:
                    raise ValueError("Language pagination stalled")
                lang_cursors.add(next_cursor)
                connection = run(LANGUAGES_QUERY, {"login": login, "repo": repo["name"],
                                                   "cursor": next_cursor})["repository"]["languages"]
        if not result["pageInfo"]["hasNextPage"]:
            break
        cursor = result["pageInfo"]["endCursor"]
        if not cursor or cursor in seen:
            raise ValueError("Repository pagination stalled")
        seen.add(cursor)
    return Snapshot(start, end, days, levels, stars,
                    contributions["totalCommitContributions"],
                    profile["pullRequests"]["totalCount"], profile["merged"]["totalCount"],
                    profile["issues"]["totalCount"], profile["repositoriesContributedTo"]["totalCount"],
                    languages)


def demo_snapshot(end: date) -> Snapshot:
    """Synthetic example, not representation of a real user's activity."""
    start = end - timedelta(days=364)
    rng = random.Random(42)
    days = {d: 0 for d in date_range(start, end)}
    all_days = list(days)
    for d in rng.sample(all_days[:-8], 115):
        days[d] = rng.randint(1, 4)
    for d in all_days[-7:]:
        days[d] = rng.randint(1, 4)
    days[all_days[-8]] = 0
    levels = {d: min(4, count) for d, count in days.items()}
    return Snapshot(start, end, days, levels, 6, 77, 20, 14, 5, 13,
                    {"Python": 8809, "C": 581, "Jupyter Notebook": 328, "Tcl": 119,
                     "Cython": 94, "Roff": 70}, "demo")


def placeholder_snapshot(end: date) -> Snapshot:
    return Snapshot(end - timedelta(days=364), end, {}, {}, None, None, None,
                    None, None, None, {}, "placeholder")


class Typeface:
    """Embed glyph outlines via SVG <defs>/<use>; no external font requests."""
    def __init__(self, file: Path):
        self.font = TTFont(file)
        self.units = self.font["head"].unitsPerEm
        self.cmap = self.font.getBestCmap()
        self.sets = {weight: self.font.getGlyphSet(location={"wght": weight})
                     for weight in (400, 600)}
        self.cache: dict[tuple[str, int], tuple[str, float]] = {}

    def glyph(self, char: str, weight: int) -> tuple[str, str, float]:
        # Use the font's missing glyph only for unsupported characters.
        name = self.cmap.get(ord(char), self.cmap[ord("?")])
        key = (name, weight)
        if key not in self.cache:
            glyph = self.sets[weight][name]
            pen = SVGPathPen(self.sets[weight])
            glyph.draw(pen)
            self.cache[key] = (pen.getCommands(), glyph.width)
        path, width = self.cache[key]
        gid = f"f{weight}-{self.font.getGlyphID(name)}"
        return gid, path, width


class SVG:
    def __init__(self, height: int, theme: dict, font: Typeface, title: str, desc: str):
        self.height, self.theme, self.font = height, theme, font
        self.title, self.desc = title, desc
        self.elements: list[str] = []
        self.defs: dict[str, str] = {}
        self.rect(1, 1, WIDTH - 2, height - 2, theme["bg"], 14, theme["border"])

    def add(self, content: str):
        self.elements.append(content)

    def rect(self, x, y, w, h, color, radius=0, stroke=None, sw=1):
        extra = f' stroke="{stroke}" stroke-width="{sw}"' if stroke else ""
        self.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{radius}" fill="{color}"{extra}/>')

    def line(self, x1, y1, x2, y2, color=None, sw=1):
        self.add(f'<path d="M{x1} {y1}H{x2}" stroke="{color or self.theme["border"]}" stroke-width="{sw}"/>' if y1 == y2 else
                 f'<path d="M{x1} {y1}L{x2} {y2}" stroke="{color or self.theme["border"]}" stroke-width="{sw}"/>')

    def label(self, x, y, text, size=14, color=None, weight=400, align="left"):
        text = str(text)
        glyphs = [self.font.glyph(c, weight) for c in text]
        scale = size / self.font.units
        width = sum(g[2] for g in glyphs) * scale
        if align == "right":
            x -= width
        elif align == "center":
            x -= width / 2
        parts = []
        advance = 0
        for gid, path, glyph_width in glyphs:
            if path:
                self.defs[gid] = path
                parts.append(f'<use xlink:href="#{gid}" x="{advance:.3f}"/>')
            advance += glyph_width
        self.add(f'<g fill="{color or self.theme["text"]}" transform="translate({x:.3f} {y:.3f}) scale({scale:.6f} {-scale:.6f})">{"".join(parts)}</g>')

    def logo(self, x, y, size, name, icon, icons, color=None):
        color = color or self.theme["accent"]
        if icon == "matplotlib":
            svg = (ROOT / "config/matplotlib.svg").read_text(encoding="utf-8")
            self.add(svg.replace("<svg ", f'<svg x="{x}" y="{y}" width="{size}" height="{size}" ', 1))
        elif icon in icons:
            self.add(f'<path d="{icons[icon]}" transform="translate({x} {y}) scale({size/24:.6f})" fill="{color}"/>')
        else:
            letter = {"SQL":"DB","LangGraph":"LG","LlamaIndex":"LI","RAG":"R","pgvector":"PG"}.get(name, name[:2].upper())
            self.rect(x, y, size, size, "none", 4, color)
            self.label(x + size/2, y + size*.72, letter, size*.58, color, 600, "center")

    def heading(self, name: str, subtitle: str, tag: str | None = None):
        t = self.theme
        self.rect(24, 23, 4, 38, t["accent"], 2)
        self.label(39, 39, name, 22, t["accent"], 600)
        self.label(40, 57, subtitle, 12, t["muted"])
        if tag:
            self.label(WIDTH - 26, 41, tag, 11, t["muted"], 600, "right")
        self.line(24, 74, WIDTH - 24, 74)

    def finish(self) -> str:
        defs = "".join(f'<path id="{key}" d="{val}"/>' for key, val in sorted(self.defs.items()))
        return (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
                f'width="{WIDTH}" height="{self.height}" viewBox="0 0 {WIDTH} {self.height}" '
                f'role="img" aria-labelledby="title desc"><title id="title">{escape(self.title)}</title>'
                f'<desc id="desc">{escape(self.desc)}</desc><defs>{defs}</defs>'
                + "".join(self.elements) + "</svg>\n")


def tech_overview(theme, font, groups, icons) -> str:
    s = SVG(310, theme, font, "Technical stack", "; ".join(
        g["name"] + ": " + ", ".join(i[0] for i in g["items"]) for g in groups))
    s.heading("TECHNICAL STACK", "Core technologies across AI and software engineering",
              "6 CATEGORIES")
    for i, g in enumerate(groups):
        x = 24 + (i % 3) * 286
        y = 89 + (i // 3) * 101
        s.rect(x, y, 280, 94, theme["panel"], 8, theme["border"])
        s.label(x+13, y+19, g["name"], 12, theme["text"], 600)
        s.label(x+267, y+19, str(len(g["items"])), 11, theme["muted"], 400, "right")
        s.line(x+12, y+29, x+268, y+29)
        for j, (name, icon) in enumerate(g["items"][:4]):
            xx = x+13+j*64
            s.rect(xx+7, y+38, 46, 32, theme["accent_bg"], 6)
            s.logo(xx+19, y+43, 22, name, icon, icons)
            short = {"scikit-learn":"sklearn","TensorFlow":"TF","Hugging Face":"HF",
                     "Tailwind CSS":"Tailwind","TypeScript":"TypeScript",
                     "LlamaIndex":"LlamaIndex","GitHub Actions":"Actions"}.get(name, name)
            s.label(xx+30, y+83, short, 9, theme["muted"], 400, "center")
    s.label(24, 296, "Expand a category below for the full stack.", 11, theme["muted"])
    return s.finish()


def tech_detail(theme, font, group, icons) -> str:
    items = group["items"]
    cols = min(5, len(items))
    rows = math.ceil(len(items) / cols)
    height = 90 + rows*83 + 14
    s = SVG(height, theme, font, group["name"], ", ".join(i[0] for i in items))
    s.heading(group["name"], group["subtitle"], f"{len(items)} TECHNOLOGIES")
    tile_w = (WIDTH - 48 - (cols-1)*8)/cols
    for i, (name, icon) in enumerate(items):
        x = 24+(i%cols)*(tile_w+8)
        y = 88+(i//cols)*83
        s.rect(round(x, 2), y, round(tile_w, 2), 75, theme["panel"], 8, theme["border"])
        s.logo(round(x+tile_w/2-13, 2), y+12, 26, name, icon, icons)
        s.label(x+tile_w/2, y+60, name, 13, theme["text"], 600, "center")
    return s.finish()


def display_number(value: int | None) -> str:
    return "—" if value is None else f"{value:,}"


def language_rows(languages: dict[str, int], max_items=6) -> list[tuple[str, float]]:
    cleaned = sorted(((name, size) for name, size in languages.items() if size > 0),
                     key=lambda pair: (-pair[1], pair[0]))
    total = sum(v for _, v in cleaned)
    if not total:
        return []
    if len(cleaned) > max_items:
        cleaned = cleaned[:max_items - 1] + [("Other", sum(v for _, v in cleaned[max_items - 1:]))]
    return [(name, size / total * 100) for name, size in cleaned]


def mode_tag(snap: Snapshot) -> str:
    return {"demo": "DEMO / SAMPLE DATA", "placeholder": "AWAITING FIRST SYNC",
            "live": "GITHUB API / PUBLIC VIEW"}[snap.mode]


def stats_card(theme, font, snap: Snapshot) -> str:
    rows = language_rows(snap.languages)
    metrics = [("STARS EARNED", snap.stars, "Public owned repos"),
               ("COMMITS", snap.commits, "Last 365 days"),
               ("PULL REQUESTS", snap.prs, "Visible, all time"),
               ("MERGED PRS", snap.merged, "Visible, all time"),
               ("ISSUES", snap.issues, "Visible, all time"),
               ("CONTRIBUTED REPOS", snap.repositories, "Recent, external")]
    desc = mode_tag(snap) + "; " + "; ".join(f"{m[0]}: {display_number(m[1])} ({m[2]})" for m in metrics)
    if rows:
        desc += "; Languages: " + ", ".join(f"{name} {pct:.1f}%" for name, pct in rows)
    s = SVG(405, theme, font, "GitHub overview and language usage", desc)
    s.heading("GITHUB OVERVIEW", "Activity metrics and language distribution", mode_tag(snap))
    for i, (name, value, context) in enumerate(metrics):
        x, y = 24 + (i%3)*286, 88 + (i//3)*88
        s.rect(x, y, 280, 80, theme["panel"], 8, theme["border"])
        s.label(x+12, y+18, name, 12, theme["muted"], 600)
        s.label(x+12, y+49, display_number(value), 28, theme["accent"], 600)
        s.label(x+12, y+68, context, 11, theme["muted"])
    s.line(24, 266, WIDTH-24, 266)
    s.label(24, 286, "LANGUAGE DISTRIBUTION", 15, theme["text"], 600)
    s.label(WIDTH-24, 286, "Owned public, non-fork code bytes", 11, theme["muted"], 400, "right")
    bar_x, bar_y, bar_w = 24, 298, WIDTH-48
    s.rect(bar_x, bar_y, bar_w, 10, theme["panel2"], 5)
    if rows:
        palette = ["#F7931E", "#C36A1B", "#F0BC71", "#7D8DA8", "#B8C4D3", "#7C8794"] if theme["bg"] == "#0D1117" else ["#A94F00","#DF8A33","#F0BC71","#52647D","#9AA9BB","#74808E"]
        cursor = bar_x
        for i, (_, pct) in enumerate(rows):
            w = bar_w*pct/100
            if i == len(rows)-1:
                w = bar_x+bar_w-cursor
            s.rect(round(cursor, 3), bar_y, round(max(0,w), 3), 10, palette[i], 1)
            cursor += w
        for i, (name, pct) in enumerate(rows):
            x, y = 24+(i%2)*428, 331+(i//2)*22
            s.rect(x, y-10, 10, 10, palette[i], 2)
            truncated = name if len(name) <= 30 else name[:27]+"..."
            s.label(x+18, y, truncated, 12, theme["text"])
            s.label(x+406, y, f"{pct:.1f}%", 12, theme["muted"], 600, "right")
    else:
        message = "Awaiting the first successful GitHub sync." if snap.mode == "placeholder" else "No language data available."
        s.label(24, 337, message, 14, theme["muted"])
    s.label(24, 390, ("Sample numbers for layout approval only." if snap.mode == "demo" else
                        f"Data through {snap.end.isoformat()} UTC" if snap.mode == "live" else "Metrics will appear after the first successful workflow run."),
            11, theme["muted"])
    return s.finish()


def graph_card(theme, font, snap: Snapshot) -> str:
    current, longest = streaks(snap.days, snap.start, snap.end)
    metrics = [("CONTRIBUTIONS", snap.total), ("CURRENT STREAK", current),
               ("LONGEST STREAK", longest), ("ACTIVE DAYS", snap.active)]
    if snap.mode == "placeholder":
        metrics = [(name, None) for name, _ in metrics]
    desc = mode_tag(snap) + "; " + "; ".join(f"{name}: {display_number(val)}" for name, val in metrics)
    s = SVG(325, theme, font, "Contribution activity, rolling 365 days", desc)
    s.heading("CONTRIBUTION ACTIVITY", "Rolling 365-day contribution calendar", mode_tag(snap))
    for i, (name, value) in enumerate(metrics):
        x = 24+i*215
        s.label(x, 96, name, 11, theme["muted"], 600)
        s.label(x, 130, display_number(value), 30, theme["accent"], 600)
        if i:
            s.line(x-13, 87, x-13, 136)
    s.line(24, 145, WIDTH-24, 145)
    anchor = snap.start - timedelta(days=(snap.start.weekday()+1)%7)
    cell, step = 12, 15.55
    grid_x, grid_y = 49, 176
    for i, weekday in enumerate(("Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat")):
        if i in (1,3,5):
            s.label(24, grid_y+i*step+10, weekday, 9, theme["muted"])
    previous_month = None
    labels_x = -100
    for day in date_range(snap.start, snap.end):
        delta = (day-anchor).days
        week, weekday = divmod(delta, 7)
        x, y = grid_x+week*step, grid_y+weekday*step
        if day.month != previous_month and x-labels_x > 33:
            s.label(x, grid_y-8, day.strftime("%b"), 10, theme["muted"])
            previous_month = day.month
            labels_x = x
        if snap.mode == "placeholder":
            color = theme["levels"][0]
        else:
            color = theme["levels"][snap.levels[day]]
        stroke = theme["muted"] if day == snap.end else None
        s.rect(round(x, 2), round(y, 2), cell, cell, color, 2, stroke, 1)
    s.line(24, 290, WIDTH-24, 290)
    footer = "Sample data for design preview." if snap.mode == "demo" else (
        "Calendar pending first sync." if snap.mode == "placeholder" else
        f"{snap.start.strftime('%d %b %Y')} - {snap.end.strftime('%d %b %Y')} | Streaks within this window")
    s.label(24, 310, footer, 10.5, theme["muted"])
    s.label(748, 310, "Less", 10, theme["muted"], 400, "right")
    for i, color in enumerate(theme["levels"]):
        s.rect(755+i*16, 299, 12, 12, color, 2)
    s.label(WIDTH-24, 310, "More", 10, theme["muted"], 400, "right")
    return s.finish()


def render_assets(snapshot: Snapshot, out: Path, font_file: Path, root: Path = ROOT) -> list[Path]:
    font = Typeface(font_file)
    groups = json.loads((root/"config/stack.json").read_text())
    icons = json.loads((root/"config/icons.json").read_text())
    assets = {}
    for name, theme in THEMES.items():
        assets[f"stack-{name}.svg"] = tech_overview(theme, font, groups, icons)
        for group in groups:
            assets[f"stack-{group['id']}-{name}.svg"] = tech_detail(theme, font, group, icons)
        assets[f"stats-{name}.svg"] = stats_card(theme, font, snapshot)
        assets[f"contributions-{name}.svg"] = graph_card(theme, font, snapshot)
    # Validate all files before touching any existing output.
    for svg in assets.values():
        ElementTree.fromstring(svg)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        tmp_path = Path(tmp)
        for name, svg in assets.items():
            (tmp_path/name).write_text(svg, encoding="utf-8")
        for name in assets:
            (tmp_path/name).replace(out/name)
    return [out/name for name in assets]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--login", default=os.environ.get("GITHUB_REPOSITORY_OWNER", "rudra-swnt-12"))
    parser.add_argument("--out", type=Path, default=ROOT/"assets")
    parser.add_argument("--font", type=Path, default=ROOT/"assets/fonts/FiraCode.ttf")
    special = parser.add_mutually_exclusive_group()
    special.add_argument("--demo", action="store_true")
    special.add_argument("--placeholder", action="store_true")
    args = parser.parse_args()
    today = datetime.now(timezone.utc).date()
    if args.demo:
        snap = demo_snapshot(today)
    elif args.placeholder:
        snap = placeholder_snapshot(today)
    else:
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        if not token:
            parser.error("GITHUB_TOKEN is required in live mode; use --demo for offline previews")
        snap = fetch_snapshot(args.login, token)
    paths = render_assets(snap, args.out, args.font)
    print(f"Generated {len(paths)} SVGs ({snap.mode}).")


if __name__ == "__main__":
    main()
