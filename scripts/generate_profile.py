#!/usr/bin/env python3
"""Generate portable, repository-hosted GitHub profile SVGs.

Run normally with a GitHub Actions GITHUB_TOKEN, or use --demo/--placeholder
for explicitly labelled, offline design previews. Existing assets are not
replaced when fetching or rendering fails.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import tempfile
import time
from dataclasses import dataclass
from functools import partial
from datetime import date, datetime, timedelta, timezone
from math import ceil
from pathlib import Path
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from urllib.parse import quote
from xml.etree import ElementTree
from xml.sax.saxutils import escape

from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.ttLib import TTFont

from language_sources import SourceCount, count_source_lines, environment_roots, prepare_cloc

ROOT = Path(__file__).resolve().parents[1]
WIDTH = 600
# The native paragraph and break set the section gap; this is the optical image tail.
SECTION_TAIL = 3
WIDE_CONTRIBUTION_WIDTH = 661
EXTENDED_CONTRIBUTION_WIDTH = 782
# The annotated target spans 1.196 times the previous grid, measured from its left edge.
EXTENDED_GRID_RATIO = 1.196
ONE_DAY = timedelta(days=1)
THEMES = {
    "dark": {
        "border": "#30363D", "text": "#E6EDF3", "muted": "#8B949E",
        "accent": "#F7931E",
        "calendar_padding": "#191E24",
        "levels": ["#21262D", "#633C19", "#A85B13", "#D97706", "#F7931E"],
    },
    "light": {
        "border": "#D0D7DE", "text": "#24292F", "muted": "#57606A",
        "accent": "#A94F00",
        "calendar_padding": "#DDE4EB",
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
        defaultBranchRef { name target { oid } }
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
    payload = github_json(request)
    if payload.get("errors") or not payload.get("data"):
        raise RuntimeError("GitHub GraphQL returned errors; assets were not updated: "
                           + json.dumps(payload.get("errors", []))[:1000])
    return payload["data"]


def github_json(request: Request) -> dict:
    for attempt in range(3):
        try:
            with urlopen(request, timeout=45) as response:
                return json.load(response)
        except HTTPError as exc:
            if exc.code not in (429, 500, 502, 503, 504) or attempt == 2:
                raise RuntimeError(f"GitHub API HTTP {exc.code}") from exc
        except (URLError, TimeoutError) as exc:
            if attempt == 2:
                raise RuntimeError("GitHub API connection failed") from exc
        time.sleep(2 ** attempt)
    raise RuntimeError("GitHub API unavailable")


def github_tree(token: str, login: str, name: str, oid: str) -> dict:
    repo_path = "/".join(quote(part, safe="") for part in (login, name))
    return github_json(Request(
        f"https://api.github.com/repos/{repo_path}/git/trees/{quote(oid, safe='')}?recursive=1",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                 "User-Agent": "profile-dashboard"},
    ))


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
                   now: datetime | None = None, *,
                   tree_query: Callable = github_tree, classify: Callable | None = None,
                   language_audit: list[dict] | None = None) -> Snapshot:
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
    if classify is not None:
        stars, languages = repository_totals(login, token, run, tree_query, classify, language_audit)
    else:
        with tempfile.TemporaryDirectory(prefix="profile-cloc-") as tmp:
            counter = partial(count_source_lines, cloc=prepare_cloc(Path(tmp)))
            stars, languages = repository_totals(login, token, run, tree_query, counter, language_audit)
    return Snapshot(start, end, days, levels, stars,
                    contributions["totalCommitContributions"],
                    profile["pullRequests"]["totalCount"], profile["merged"]["totalCount"],
                    profile["issues"]["totalCount"], profile["repositoriesContributedTo"]["totalCount"],
                    languages)


def repository_totals(login, token, run, tree_query, classify, language_audit):
    stars = 0
    languages: dict[str, int] = {}
    cursor = None
    seen = set()
    while True:
        result = run(REPOS_QUERY, {"login": login, "cursor": cursor})["user"]["repositories"]
        for repo in result["nodes"]:
            stars += repo["stargazerCount"]
            # The auto-generated profile repo should not inflate language usage.
            name = repo["name"]
            if name.lower() == login.lower():
                continue
            default = repo["defaultBranchRef"]
            reported: dict[str, int] = {}
            connection = repo["languages"]
            lang_cursors = set()
            while True:
                for edge in connection["edges"]:
                    size = int(edge["size"])
                    if size < 0:
                        raise ValueError("Invalid language size")
                    language = edge["node"]["name"]
                    if size:
                        reported[language] = reported.get(language, 0) + size
                if not connection["pageInfo"]["hasNextPage"]:
                    break
                next_cursor = connection["pageInfo"]["endCursor"]
                if not next_cursor or next_cursor in lang_cursors:
                    raise ValueError("Language pagination stalled")
                lang_cursors.add(next_cursor)
                connection = run(LANGUAGES_QUERY, {"login": login, "repo": repo["name"],
                                                   "cursor": next_cursor})["repository"]["languages"]
            excluded: list[str] = []
            excluded_counts = {}
            counts = SourceCount()
            if default:
                branch = default["name"]
                oid = default["target"]["oid"]
                tree = tree_query(token, login, name, oid)
                excluded = environment_roots(tree)
                if language_audit is not None:
                    excluded_counts = {
                        path: sum(node["type"] == "blob" and node["path"].startswith(path + "/")
                                  for node in tree["tree"])
                        for path in excluded
                    }
                counts = classify(login, name, branch, oid, excluded)
            for language, lines in counts.lines.items():
                if lines:
                    languages[language] = languages.get(language, 0) + lines
            if language_audit is not None:
                language_audit.append({
                    "repository": f"{login}/{name}",
                    "default_branch": default["name"] if default else None,
                    "commit": default["target"]["oid"] if default else None,
                    "environment_paths": excluded_counts,
                    "reported_bytes": reported,
                    "previous_clean_bytes": counts.linguist_bytes if excluded else reported,
                    "source_lines": counts.lines,
                    "notebooks": counts.notebooks,
                    "excluded_files": counts.excluded_files,
                })
        if not result["pageInfo"]["hasNextPage"]:
            break
        cursor = result["pageInfo"]["endCursor"]
        if not cursor or cursor in seen:
            raise ValueError("Repository pagination stalled")
        seen.add(cursor)
    return stars, languages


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
    def __init__(self, file: Path, weights=(400, 600)):
        self.font = TTFont(file)
        self.units = self.font["head"].unitsPerEm
        self.cmap = self.font.getBestCmap()
        self.sets = {weight: self.font.getGlyphSet(location={"wght": weight})
                     for weight in weights}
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
    def __init__(self, height: int, theme: dict, font: Typeface, title: str, desc: str, width: int = WIDTH):
        self.height, self.theme, self.font = height, theme, font
        self.width = width
        self.title, self.desc = title, desc
        self.elements: list[str] = []
        self.defs: dict[str, str] = {}

    def add(self, content: str):
        self.elements.append(content)

    def rect(self, x, y, w, h, color, radius=0, stroke=None, sw=1):
        extra = f' stroke="{stroke}" stroke-width="{sw}"' if stroke else ""
        self.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{radius}" fill="{color}"{extra}/>')

    def line(self, x1, y1, x2, y2, color=None, sw=1):
        self.add(f'<path d="M{x1} {y1}H{x2}" stroke="{color or self.theme["border"]}" stroke-width="{sw}"/>' if y1 == y2 else
                 f'<path d="M{x1} {y1}L{x2} {y2}" stroke="{color or self.theme["border"]}" stroke-width="{sw}"/>')

    def label(self, x, y, text, size=14, color=None, weight=400, align="left", letter_spacing=0):
        text = str(text)
        glyphs = [self.font.glyph(c, weight) for c in text]
        scale = size / self.font.units
        width = sum(g[2] for g in glyphs) * scale + max(0, len(glyphs) - 1) * letter_spacing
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
            advance += glyph_width + letter_spacing / scale
        self.add(f'<g fill="{color or self.theme["text"]}" transform="translate({x:.3f} {y:.3f}) scale({scale:.6f} {-scale:.6f})">{"".join(parts)}</g>')

    def finish(self) -> str:
        defs = "".join(f'<path id="{key}" d="{val}"/>' for key, val in sorted(self.defs.items()))
        return (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
                f'width="{self.width}" height="{self.height}" viewBox="0 0 {self.width} {self.height}" '
                f'role="img" aria-labelledby="title desc"><title id="title">{escape(self.title)}</title>'
                f'<desc id="desc">{escape(self.desc)}</desc><defs>{defs}</defs>'
                + "".join(self.elements) + "</svg>\n")


def display_number(value: int | None) -> str:
    return "—" if value is None else f"{value:,}"


VISIBLE_LANGUAGES = 6


def language_rows(languages: dict[str, int], max_languages=VISIBLE_LANGUAGES) -> list[tuple[str, int]]:
    ranked = sorted(((name, size) for name, size in languages.items() if size > 0),
                    key=lambda pair: (-pair[1], pair[0]))
    if len(ranked) > max_languages:
        ranked = ranked[:max_languages] + [("Other", sum(v for _, v in ranked[max_languages:]))]
    return ranked


def rounded_language_percentages(rows: list[tuple[str, int]]) -> list[int]:
    """Round each share independently to tenths using all source lines."""
    total = sum(size for _, size in rows)
    if not total:
        return []
    return [(size * 1000 + total // 2) // total for _, size in rows]


def mode_tag(snap: Snapshot) -> str:
    return {"demo": "DEMO / SAMPLE DATA", "placeholder": "AWAITING FIRST SYNC",
            "live": "GITHUB API / PUBLIC VIEW"}[snap.mode]


def text_width(font, text, size, weight=400):
    return sum(font.glyph(char, weight)[2] for char in text) * size / font.units


def text_bottom(font, text, baseline, size, weight=400):
    """Locate the lowest painted glyph for optical section spacing."""
    glyphs = font.sets[weight]
    bottom = 0
    for char in set(text):
        pen = BoundsPen(glyphs)
        glyphs[font.cmap.get(ord(char), font.cmap[ord("?")])].draw(pen)
        if pen.bounds is not None:
            bottom = min(bottom, pen.bounds[1])
    return baseline - bottom * size / font.units


def section_canvas_height(visible_bottom):
    return ceil(visible_bottom + SECTION_TAIL)


def column_positions(widths, content_width):
    """Spread the measured column bounds with equal space between them."""
    gap = max(0, (content_width - sum(widths)) / (len(widths) - 1))
    positions = [0]
    for width in widths[:-1]:
        positions.append(positions[-1] + width + gap)
    return positions


def stats_card(theme, font, snap: Snapshot, *, canvas_width=WIDTH) -> str:
    content_width = heatmap_layout(snap.end, canvas_width).right
    legend_column = (content_width - 16) / 2
    rows = language_rows(snap.languages)
    tenths = rounded_language_percentages(rows)
    visible = list(zip(rows, tenths))[:VISIBLE_LANGUAGES]
    total_lines = sum(lines for _, lines in rows)
    metrics = [
        ("Stars earned", snap.stars, "Public owned repos"),
        ("Commits", snap.commits, "Last 365 days"),
        ("Pull requests", snap.prs, "Visible, all time"),
        ("Merged PRs", snap.merged, "Visible, all time"),
        ("Issues", snap.issues, "Visible, all time"),
        ("Contributed repos", snap.repositories, "Recent, external"),
    ]
    desc = mode_tag(snap) + "; " + "; ".join(
        f"{name}: {display_number(value)} ({context})" for name, value, context in metrics
    )
    if rows:
        desc += "; Languages: " + ", ".join(f"{name} {value / 10:.1f}%" for (name, _), value in visible)
        if len(rows) > VISIBLE_LANGUAGES:
            desc += f"; Unlabelled remainder: {tenths[-1] / 10:.1f}%"
    legend_rows = max(1, (len(visible) + 1) // 2)
    legend_height = 28 + (legend_rows - 1) * 31
    content_height = 341 + legend_height
    status = f"Through {snap.end.isoformat()} UTC" if snap.mode == "live" else mode_tag(snap)
    status_y = content_height - 8
    height = section_canvas_height(text_bottom(font, status, status_y, 15))
    s = SVG(height, theme, font, "GitHub statistics and language usage", desc, width=canvas_width)
    widths = [
        max(
            max(text_width(font, display_number(value), 35, 600),
                text_width(font, name, 18, 600), text_width(font, context, 15))
            for name, value, context in metrics[column::3]
        )
        for column in range(3)
    ]
    positions = column_positions(widths, content_width)
    for i, (name, value, context) in enumerate(metrics):
        x, y = positions[i % 3], (i // 3) * 105
        s.label(x, y + 36, display_number(value), 35, theme["accent"], 600)
        s.label(x, y + 64, name, 18, weight=600)
        s.label(x, y + 85, context, 15, theme["muted"])

    s.line(0, 220, round(content_width, 3), 220)
    s.label(0, 262, "Languages", 20, weight=600)
    s.label(0, 284, "Source lines of code across owned public repositories", 16, theme["muted"])
    palette = [theme["accent"], "#C36A1B", "#F0BC71", "#7D8DA8", "#A1AEC1", "#6C7786"]
    if rows:
        x = 0
        for i, (_, lines) in enumerate(rows):
            right = content_width if i == len(rows) - 1 else x + content_width * lines / total_lines
            color = palette[i] if i < VISIBLE_LANGUAGES else theme["border"]
            s.rect(round(x, 3), 302, round(right - x, 3), 9, color)
            x = right
        for i, ((name, _), value) in enumerate(visible):
            lx, ly = (i % 2) * (legend_column + 16), 336 + (i // 2) * 31
            s.rect(round(lx, 3), ly - 11, 11, 11, palette[i], 2)
            shortened = name if len(name) <= 21 else name[:18] + "..."
            s.label(lx + 20, ly, shortened, 17)
            s.label(lx + legend_column, ly, f"{value / 10:.1f}%", 17, theme["muted"], 400, "right")
    else:
        s.label(0, 332, "No language data available.", 17, theme["muted"])
    s.label(0, status_y, status, 15, theme["muted"])
    return s.finish()


def heatmap_start(end: date) -> date:
    """Start of the current calendar month and the five preceding it."""
    year, month = divmod(end.year * 12 + end.month - 1 - 5, 12)
    return date(year, month + 1, 1)


@dataclass(frozen=True)
class HeatmapLayout:
    start: date
    anchor: date
    last: date
    weeks: int
    left: int
    scale: float
    grid_width: float

    @property
    def right(self) -> float:
        return self.left + self.grid_width


def heatmap_layout(end: date, canvas_width: int) -> HeatmapLayout:
    start = heatmap_start(end)
    anchor = start - timedelta(days=(start.weekday() + 1) % 7)
    last = end + timedelta(days=(5 - end.weekday()) % 7)
    weeks = ((last - anchor).days + 1) // 7
    left = 32 if canvas_width == WIDTH else 46
    nominal_width = weeks * 18 + (weeks - 1) * 5
    original_scale = min(1, (WIDTH - 46) / nominal_width)
    fit_width = min(canvas_width, WIDE_CONTRIBUTION_WIDTH)
    scale = min(original_scale * 1.11, (fit_width - left) / nominal_width)
    grid_width = nominal_width * scale
    if canvas_width == EXTENDED_CONTRIBUTION_WIDTH:
        grid_width *= EXTENDED_GRID_RATIO
    return HeatmapLayout(start, anchor, last, weeks, left, scale, grid_width)


def graph_card(theme, font, snap: Snapshot, *, wide=False, extended=False) -> str:
    current, longest = streaks(snap.days, snap.start, snap.end)
    metrics = [
        ("Contributions", snap.total), ("Current streak", current),
        ("Longest streak", longest), ("Active days", snap.active),
    ]
    if snap.mode == "placeholder":
        metrics = [(name, None) for name, _ in metrics]
    svg_width = EXTENDED_CONTRIBUTION_WIDTH if extended else WIDE_CONTRIBUTION_WIDTH if wide else WIDTH
    layout = heatmap_layout(snap.end, svg_width)
    start = layout.start
    desc = mode_tag(snap) + "; Rolling 365-day metrics; " + "; ".join(
        f"{name}: {display_number(value)}" for name, value in metrics
    )
    desc += f"; Six-month calendar: {start.isoformat()} to {snap.end.isoformat()} UTC"
    anchor, last, weeks = layout.anchor, layout.last, layout.weeks
    left, scale, grid_width = layout.left, layout.scale, layout.grid_width
    top = 220
    height, gap_x, gap_y, radius = 10, 5, 4, 2
    horizontal_gap = gap_x * scale
    cell_width = (grid_width - (weeks - 1) * horizontal_gap) / weeks
    cell_height = height * scale
    step_x, step_y = cell_width + horizontal_gap, (height + gap_y) * scale
    legend_offset = left + grid_width - 599 if extended else 0
    footer_top = round(top + 6 * step_y + cell_height) + 24
    footer_baseline = footer_top + 12
    s = SVG(footer_baseline + 27, theme, font, "Contribution activity", desc, width=svg_width)
    s.label(0, 26, "Rolling 365 days", 15, theme["muted"])
    sizes = (44, 34, 34, 34)
    numbers = [display_number(value) for _, value in metrics]
    number_widths = [text_width(font, number, size, 600)
                     for number, size in zip(numbers, sizes)]
    widths = [
        max(text_width(font, name, 16, 600),
            width + (5 + text_width(font, "d", 16) if i and value is not None else 0))
        for i, ((name, value), width) in enumerate(zip(metrics, number_widths))
    ]
    positions = column_positions(widths, layout.right)
    for i, (name, value) in enumerate(metrics):
        x = positions[i]
        s.label(x, 77, numbers[i], sizes[i], theme["accent"], 600)
        s.label(x, 104, name, 16, weight=600)
        if i and value is not None:
            s.label(x + number_widths[i] + 5, 77, "d", 16, theme["muted"])
    divider = round((widths[0] + positions[1]) / 2, 3)
    s.line(divider, 49, divider, 106)

    s.label(0, 169, "Last six calendar months", 18, weight=600)
    for weekday, label in ((1, "Mon"), (3, "Wed"), (5, "Fri")):
        s.label(0, top + weekday * step_y + cell_height / 2 + 5, label, 15, theme["muted"])
    for day in date_range(anchor, last):
        week, weekday = divmod((day - anchor).days, 7)
        x, y = round(left + week * step_x, 3), round(top + weekday * step_y, 3)
        in_range = start <= day <= snap.end
        if in_range and day.day == 1:
            # Center each month over its first week, keeping the last label in bounds.
            label_x = min(x + cell_width / 2, svg_width - 16)
            s.label(label_x, top - 12, day.strftime("%b"), 16,
                    theme["muted"], align="center")
        if in_range:
            level = snap.levels[day] if snap.mode != "placeholder" else 0
            fill = theme["levels"][level]
        else:
            fill = theme["calendar_padding"]
        s.rect(x, y, round(cell_width, 3), round(cell_height, 3), fill, round(radius * scale, 3),
               theme["muted"] if day == snap.end else None)

    status = (f"{start:%d %b %Y} - {snap.end:%d %b %Y} UTC"
              if snap.mode == "live" else mode_tag(snap))
    s.label(0, footer_baseline, status, 15, theme["muted"])
    s.label(425 + legend_offset, footer_baseline, "Less", 15, theme["muted"])
    for i, color in enumerate(theme["levels"]):
        s.rect(round(471 + i * 17 + legend_offset, 3), footer_top, 13, 13, color, 2)
    s.label(599 + legend_offset, footer_baseline, "More", 15, theme["muted"], 400, "right")
    return s.finish()


def render_assets(snapshot: Snapshot, out: Path, font_file: Path) -> list[Path]:
    font = Typeface(font_file)
    assets = {}
    for name, theme in THEMES.items():
        assets[f"stats-{name}.svg"] = stats_card(theme, font, snapshot)
        assets[f"stats-wide-{name}.svg"] = stats_card(theme, font, snapshot, canvas_width=WIDE_CONTRIBUTION_WIDTH)
        assets[f"stats-extended-{name}.svg"] = stats_card(theme, font, snapshot, canvas_width=EXTENDED_CONTRIBUTION_WIDTH)
        assets[f"contributions-{name}.svg"] = graph_card(theme, font, snapshot)
        assets[f"contributions-wide-{name}.svg"] = graph_card(theme, font, snapshot, wide=True)
        assets[f"contributions-extended-{name}.svg"] = graph_card(theme, font, snapshot, extended=True)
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
    parser.add_argument("--language-audit", type=Path,
                        help="Write public per-repository source lines, notebook counts, and exclusions as JSON")
    special = parser.add_mutually_exclusive_group()
    special.add_argument("--demo", action="store_true")
    special.add_argument("--placeholder", action="store_true")
    args = parser.parse_args()
    if args.language_audit and (args.demo or args.placeholder):
        parser.error("--language-audit requires a live run")
    audit = [] if args.language_audit else None
    today = datetime.now(timezone.utc).date()
    if args.demo:
        snap = demo_snapshot(today)
    elif args.placeholder:
        snap = placeholder_snapshot(today)
    else:
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        if not token:
            parser.error("GITHUB_TOKEN is required in live mode; use --demo for offline previews")
        snap = fetch_snapshot(args.login, token, language_audit=audit)
    paths = render_assets(snap, args.out, args.font)
    if args.language_audit:
        args.language_audit.write_text(json.dumps({
            "as_of": snap.end.isoformat(), "repositories": audit, "source_lines": snap.languages,
        }, indent=2) + "\n", encoding="utf-8")
    print(f"Generated {len(paths)} SVGs ({snap.mode}).")


if __name__ == "__main__":
    main()
