import importlib.util
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
spec = importlib.util.spec_from_file_location("generate_profile", ROOT/"scripts/generate_profile.py")
gp = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = gp
spec.loader.exec_module(gp)


class TestMetrics(unittest.TestCase):
    def test_current_streak_with_today_still_empty(self):
        start = date(2026,12,1)
        days = {start + timedelta(days=i): v for i,v in enumerate([1,1,0,1,1,1,0])}
        self.assertEqual(gp.streaks(days,start,start+timedelta(days=6)), (3,3))

    def test_streak_really_broken(self):
        start = date(2026,12,1)
        days = {start:4,start+timedelta(days=1):1}
        self.assertEqual(gp.streaks(days,start,start+timedelta(days=4)), (0,2))

    def test_current_streak_including_today(self):
        start = date(2026,12,1)
        self.assertEqual(gp.streaks({start:1},start,start), (1,1))

    def test_language_rows_rest_bucket(self):
        result = gp.language_rows({f"Lang{i}": 9-i for i in range(9)})
        self.assertEqual(len(result), 7)
        self.assertEqual(result[-1], ("Other", 6))
        self.assertEqual(gp.rounded_language_percentages(result)[0], 200)
        self.assertEqual(gp.rounded_language_percentages(result)[-1], 133)
        self.assertEqual(gp.language_rows({"Unused":0}), [])

    def test_language_rounding_does_not_redistribute_tenths(self):
        rows = gp.language_rows({"Z": 1, "A": 1, "B": 1})
        self.assertEqual(rows, [("A", 1), ("B", 1), ("Z", 1)])
        self.assertEqual(gp.rounded_language_percentages(rows), [333, 333, 333])

    def calendar(self, start, end):
        days = [{"date": d.isoformat(), "contributionCount": int(d==end),
                 "contributionLevel": "FIRST_QUARTILE" if d==end else "NONE"}
                for d in gp.date_range(start,end)]
        return {"totalContributions":1,"weeks":[{"contributionDays":days[n:n+7]}
                                               for n in range(0,len(days),7)]}

    def test_missing_calendar_does_not_become_zero(self):
        day=date(2026,12,25)
        calendar={"totalContributions":0,"weeks":[]}
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            gp.parse_calendar(calendar,day,day)

    def test_invalid_calendar_total_rejected(self):
        day=date(2026,12,25)
        calendar=self.calendar(day,day)
        calendar["totalContributions"]=2
        with self.assertRaisesRegex(ValueError, "total"):
            gp.parse_calendar(calendar,day,day)

    def test_query_paginates_repos_and_languages(self):
        end=date(2026,12,25)
        start=end-timedelta(days=364)
        calendar=self.calendar(start,end)
        cursor_calls=[]
        trees=[]
        def tree_query(token, login, name, oid):
            trees.append((name, oid))
            return {"truncated": False, "tree": []}
        def default_branch(oid):
            return {"name": "main", "target":{"oid":oid}}
        def conn(edges, next_page=False, cursor=None):
            return {"edges":[{"node":{"name":n},"size":v} for n,v in edges],
                    "pageInfo":{"hasNextPage":next_page,"endCursor":cursor}}
        def query(q, v):
            if q==gp.USER_QUERY:
                return {"user":{"login":"sample","pullRequests":{"totalCount":6},
                                "merged":{"totalCount":4},"issues":{"totalCount":2},
                                "repositoriesContributedTo":{"totalCount":3},
                                "contributionsCollection":{"totalCommitContributions":9,
                                                           "contributionCalendar":calendar}}}
            if q==gp.REPOS_QUERY:
                cursor_calls.append(("repo",v["cursor"]))
                if v["cursor"] is None:
                    nodes=[{"name":"sample","stargazerCount":1,"languages":conn([("SVG",1000)])},
                           {"name":"prism","stargazerCount":5,"defaultBranchRef":default_branch("abc"),
                            "languages":conn([("Python",75)],True,"more-lang")}]
                    return {"user":{"repositories":{"nodes":nodes,"pageInfo":{"hasNextPage":True,"endCursor":"page2"}}}}
                return {"user":{"repositories":{"nodes":[{"name":"orion","stargazerCount":2,"defaultBranchRef":default_branch("def"),
                    "languages":conn([("Python",5),("TypeScript",5)])}],"pageInfo":{"hasNextPage":False,"endCursor":None}}}}
            if q==gp.LANGUAGES_QUERY:
                cursor_calls.append(("language",v["cursor"]))
                return {"repository":{"languages":conn([("C++",15)])}}
            self.fail("unexpected query")
        stats=gp.fetch_snapshot("sample","unused",query,datetime(2026,12,25,12,tzinfo=timezone.utc),
                                tree_query=tree_query, classify=lambda login, name, branch, oid, excluded:
                                gp.SourceCount(lines={"Python": 75, "C++": 15} if name == "prism"
                                               else {"Python": 5, "TypeScript": 5}))
        self.assertEqual(trees, [("prism", "abc"), ("orion", "def")])
        self.assertEqual(stats.stars,8)
        self.assertEqual(stats.merged,4)
        self.assertEqual(stats.commits,9)
        self.assertEqual(stats.languages,{"Python":80,"C++":15,"TypeScript":5})
        self.assertEqual(stats.total,1)
        self.assertEqual(cursor_calls,[("repo",None),("language","more-lang"),("repo","page2")])

        def found_environment(token, login, name, oid):
            paths = ["venv/conda-meta/history"] if name == "prism" else []
            return {"truncated": False, "tree": [{"type": "blob", "path": path} for path in paths]}

        def clean(login, name, branch, oid, paths):
            if name == "prism":
                self.assertEqual((login, name, branch, oid, paths),
                                 ("sample", "prism", "main", "abc", ["venv"]))
                return gp.SourceCount(lines={"Python": 7}, linguist_bytes={"Python": 30})
            expected = ("sample", "orion", "main", "def", [])
            self.assertEqual((login, name, branch, oid, paths), expected)
            return gp.SourceCount(lines={"Python": 5, "TypeScript": 5})

        audit = []
        corrected = gp.fetch_snapshot("sample", "unused", query, datetime(2026, 12, 25, 12, tzinfo=timezone.utc),
                                      tree_query=found_environment, classify=clean, language_audit=audit)
        self.assertEqual(corrected.languages, {"Python": 12, "TypeScript": 5})
        self.assertEqual(corrected.stars, stats.stars)
        self.assertEqual(corrected.total, stats.total)
        self.assertEqual(audit[0]["reported_bytes"], {"Python": 75, "C++": 15})
        self.assertEqual(audit[0]["source_lines"], {"Python": 7})
        self.assertEqual(audit[0]["previous_clean_bytes"], {"Python": 30})
        self.assertNotIn("sample/sample", [repo["repository"] for repo in audit])



class TestRendering(unittest.TestCase):
    def test_six_visible_languages_keep_the_full_sloc_denominator(self):
        from dataclasses import replace
        namespace = {"svg": "http://www.w3.org/2000/svg"}
        font = gp.Typeface(ROOT / "assets/fonts/FiraCode.ttf")
        counts = {f"Language {i + 1}": (10 - i) * 1000 for i in range(10)}
        snap = replace(gp.demo_snapshot(date(2026, 12, 29)), languages=counts)
        for width in (gp.WIDTH, gp.EXTENDED_CONTRIBUTION_WIDTH):
            svg = ElementTree.fromstring(gp.stats_card(gp.THEMES["dark"], font, snap, canvas_width=width))
            rects = svg.findall("svg:rect", namespace)
            bar = [element for element in rects if element.get("y") == "302"]
            swatches = [element for element in rects if element.get("height") == "11"]
            self.assertEqual(len(bar), 7)
            self.assertEqual(len(swatches), 6)
            self.assertEqual(sorted(float(rect.get("y")) for rect in swatches),
                             [325, 325, 356, 356, 387, 387])
            self.assertEqual(bar[-1].get("fill"), gp.THEMES["dark"]["border"])
            desc = svg.find("svg:desc", namespace).text
            self.assertIn("Language 1 18.2%", desc)
            self.assertIn("Unlabelled remainder: 18.2%", desc)
            self.assertNotIn("Language 7 ", desc)
            self.assertNotIn("Other ", desc)
            edge = float(bar[-1].get("x")) + float(bar[-1].get("width"))
            self.assertAlmostEqual(float(bar[0].get("width")) / edge, 10000 / sum(counts.values()), places=5)
            self.assertAlmostEqual(float(bar[-1].get("width")) / edge,
                                   10000 / sum(counts.values()), places=5)
            six_only = replace(snap, languages=dict(list(counts.items())[:6]))
            six_svg = ElementTree.fromstring(gp.stats_card(
                gp.THEMES["dark"], font, six_only, canvas_width=width))
            self.assertEqual(svg.get("height"), six_svg.get("height"))

    def test_demo_and_placeholder_xml_and_internal_references(self):
        font=ROOT/"assets/fonts/FiraCode.ttf"
        day=date(2026,12,25)
        for snap in [gp.demo_snapshot(day),gp.placeholder_snapshot(day)]:
            with tempfile.TemporaryDirectory() as tmp:
                output=Path(tmp)
                files=gp.render_assets(snap,output,font)
                self.assertEqual(len(files),12)
                for path in files:
                    svg=ElementTree.parse(path).getroot()
                    expected_width = {
                        "extended": gp.EXTENDED_CONTRIBUTION_WIDTH,
                        "wide": gp.WIDE_CONTRIBUTION_WIDTH,
                    }.get(path.stem.split("-")[1], gp.WIDTH)
                    self.assertEqual(int(svg.attrib["width"]), expected_width)
                    ids={n.get("id") for n in svg.iter() if n.get("id")}
                    for node in svg.iter():
                        link=node.get("{http://www.w3.org/1999/xlink}href")
                        if link:
                            self.assertTrue(link.startswith("#") and link[1:] in ids,
                                            f"Bad glyph reference in {path}")
                stats=(output/"stats-dark.svg").read_text()
                contribution=(output/"contributions-light.svg").read_text()
                self.assertIn(gp.mode_tag(snap),stats)
                self.assertIn(gp.mode_tag(snap),contribution)
                if snap.mode=="placeholder":
                    self.assertIn("awaiting first sync", stats.lower())
                    self.assertNotIn("STARS EARNED: 0",stats)

    def test_readme_targets_exist(self):
        import re
        readme=(ROOT/"README.md").read_text()
        for path in re.findall(r'(?:srcset|src)="(\./assets/[^"]+)"',readme):
            self.assertTrue((ROOT/path).is_file(),path)

if __name__=="__main__":
    unittest.main()

class TestFailureSafety(unittest.TestCase):
    def test_fetch_failure_leaves_existing_assets_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            asset = Path(tmp) / 'stats-dark.svg'
            asset.write_text('last successful asset')
            def fail(query, variables):
                raise RuntimeError('API unavailable')
            with self.assertRaisesRegex(RuntimeError, 'API unavailable'):
                gp.fetch_snapshot('sample', 'unused', fail)
            self.assertEqual(asset.read_text(), 'last successful asset')

    def test_checked_in_cards_are_not_demo(self):
        for name in ('stats-dark.svg', 'stats-light.svg', 'contributions-dark.svg', 'contributions-light.svg'):
            self.assertNotIn('DEMO / SAMPLE DATA', (ROOT / 'assets' / name).read_text())

class TestLiveFailureSafety(unittest.TestCase):
    def test_main_preserves_all_assets_when_api_fails(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            expected = {'stats-dark.svg': b'last stats', 'contributions-light.svg': b'last calendar'}
            for name, contents in expected.items():
                (out / name).write_bytes(contents)
            with patch.object(sys, 'argv', ['generate_profile.py', '--out', str(out)]), \
                 patch.dict('os.environ', {'GITHUB_TOKEN': 'test-only'}), \
                 patch.object(gp, 'github_query', side_effect=RuntimeError('GitHub API HTTP 403')):
                with self.assertRaisesRegex(RuntimeError, '403'):
                    gp.main()
            self.assertEqual({p.name: p.read_bytes() for p in out.iterdir()}, expected)

    def test_graphql_errors_reject_partial_data(self):
        import io
        from unittest.mock import patch
        response = io.BytesIO(b'{"data":{"user":{}},"errors":[{"message":"denied"}]}')
        with patch.object(gp, 'urlopen', return_value=response):
            with self.assertRaisesRegex(RuntimeError, 'GraphQL returned errors'):
                gp.github_query('test-only', 'query', {})


class TestConsoleLayout(unittest.TestCase):
    def test_heatmap_preserves_day_order_and_intensity_in_continuous_weeks(self):
        snapshot = gp.demo_snapshot(date(2026, 12, 25))
        font = gp.Typeface(ROOT / 'assets/fonts/FiraCode.ttf')
        for theme in gp.THEMES.values():
            svg = ElementTree.fromstring(gp.graph_card(theme, font, snapshot))
            rectangles = svg.findall('{http://www.w3.org/2000/svg}rect')
            expected = list(gp.date_range(date(2026, 7, 1), snapshot.end))
            grid, legend = rectangles[:-5], rectangles[-5:]
            days = [cell for cell in grid if cell.get("fill") != theme["calendar_padding"]]
            self.assertNotIn(theme["calendar_padding"], theme["levels"])
            self.assertEqual([cell.get("fill") for cell in legend], theme["levels"])
            self.assertEqual(
                [cell.get("fill") for cell in days],
                [theme["levels"][snapshot.levels[day]] for day in expected],
            )
            self.assertEqual(len(grid), 26 * 7)
            for cell in grid[:3] + grid[-1:]:
                self.assertEqual(cell.get("fill"), theme["calendar_padding"])
                self.assertIsNone(cell.get("stroke"))
            self.assertEqual(len(grid) - len(days), 4)
            self.assertEqual(sum(cell.get("stroke") is not None for cell in days), 1)
            self.assertIsNotNone(days[-1].get("stroke"))
            xs = sorted({float(cell.get("x")) for cell in grid})
            ys = sorted({float(cell.get("y")) for cell in grid})
            width, height = (float(grid[0].get(axis)) for axis in ("width", "height"))
            scale = width / 18
            self.assertAlmostEqual(width / height, 1.8, places=3)
            self.assertAlmostEqual(float(grid[0].get("rx")), 2 * scale, delta=.002)
            self.assertEqual(len(xs), 26)
            self.assertEqual(len(ys), 7)
            for axis, size, gap in ((xs, width, 5), (ys, height, 4)):
                for left, right in zip(axis, axis[1:]):
                    self.assertAlmostEqual(right - left - size, gap * scale, delta=.002)
            self.assertAlmostEqual(xs[-1] + width, 600, delta=.002)
            self.assertAlmostEqual(float(legend[0].get("y")) - ys[-1] - height, 24, delta=.5)
            for i, cell in enumerate(grid):
                week, weekday = divmod(i, 7)
                self.assertEqual((float(cell.get("x")), float(cell.get("y"))),
                                 (xs[week], ys[weekday]))
                self.assertEqual(float(cell.get("width")), width)
                self.assertEqual(float(cell.get("height")), height)
                self.assertEqual(cell.get("rx"), grid[0].get("rx"))

    def test_heatmap_month_boundaries(self):
        for end, start in (
            (date(2026, 1, 1), date(2025, 8, 1)),
            (date(2024, 2, 29), date(2023, 9, 1)),
            (date(2026, 8, 31), date(2026, 3, 1)),
            (date(2026, 12, 1), date(2026, 7, 1)),
        ):
            with self.subTest(end=end):
                self.assertEqual(gp.heatmap_start(end), start)

    def test_metrics_include_activity_outside_heatmap(self):
        end = date(2026, 12, 25)
        start = end - timedelta(days=364)
        days = dict.fromkeys(gp.date_range(start, end), 0)
        days.update({start: 3, start + timedelta(days=1): 2, end: 1})
        snapshot = gp.Snapshot(start, end, days, dict.fromkeys(days, 0),
                               None, None, None, None, None, None, {})
        font = gp.Typeface(ROOT / 'assets/fonts/FiraCode.ttf')
        svg = ElementTree.fromstring(gp.graph_card(gp.THEMES["dark"], font, snapshot))
        desc = svg.find('{http://www.w3.org/2000/svg}desc').text
        self.assertIn("Rolling 365-day metrics", desc)
        self.assertIn("Contributions: 6; Current streak: 1; Longest streak: 2; Active days: 3", desc)
        self.assertIn("Six-month calendar: 2026-07-01 to 2026-12-25 UTC", desc)

    def test_enlarged_heatmap_preserves_metrics_and_fits_both_canvases(self):
        snapshot = gp.demo_snapshot(date(2026, 12, 25))
        theme = gp.THEMES["dark"]
        font = gp.Typeface(ROOT / 'assets/fonts/FiraCode.ttf')
        namespace = {"svg": "http://www.w3.org/2000/svg"}
        narrow = ElementTree.fromstring(gp.graph_card(theme, font, snapshot))
        wide = ElementTree.fromstring(gp.graph_card(theme, font, snapshot, wide=True))
        self.assertEqual(narrow.find("svg:desc", namespace).text,
                         wide.find("svg:desc", namespace).text)
        for old, new in zip(narrow.findall("svg:g", namespace)[:13],
                            wide.findall("svg:g", namespace)[:13], strict=True):
            self.assertEqual(old.get("transform").split()[1:], new.get("transform").split()[1:])
            self.assertEqual(old.get("fill"), new.get("fill"))
            self.assertEqual([ElementTree.tostring(glyph) for glyph in old],
                             [ElementTree.tostring(glyph) for glyph in new])
        narrow_grid = narrow.findall("svg:rect", namespace)[:-5]
        wide_grid = wide.findall("svg:rect", namespace)[:-5]
        self.assertAlmostEqual(float(wide_grid[0].get("width")) /
                               float(narrow_grid[0].get("width")),
                               615 / 568, places=3)
        for image, grid in ((narrow, narrow_grid), (wide, wide_grid)):
            self.assertEqual(len(grid), 26 * 7)
            self.assertAlmostEqual(max(float(cell.get("x")) + float(cell.get("width"))
                                       for cell in grid), int(image.get("width")), delta=.1)
        self.assertEqual([cell.get("fill") for cell in narrow_grid],
                         [cell.get("fill") for cell in wide_grid])

    def test_extended_heatmap_changes_only_horizontal_geometry(self):
        snapshot = gp.demo_snapshot(date(2026, 12, 25))
        font = gp.Typeface(ROOT / 'assets/fonts/FiraCode.ttf')
        namespace = {"svg": "http://www.w3.org/2000/svg"}
        theme = gp.THEMES["dark"]
        wide, extended = (ElementTree.fromstring(gp.graph_card(theme, font, snapshot, **opts))
                          for opts in ({"wide": True}, {"extended": True}))
        self.assertEqual(extended.get("height"), wide.get("height"))
        self.assertEqual(extended.find("svg:desc", namespace).text,
                         wide.find("svg:desc", namespace).text)
        previous = wide.findall("svg:rect", namespace)[:-5]
        expanded = extended.findall("svg:rect", namespace)[:-5]
        self.assertEqual(len(previous), len(expanded))
        self.assertEqual(previous[0].get("x"), expanded[0].get("x"))
        for old, new in zip(previous, expanded, strict=True):
            self.assertEqual({k: v for k, v in old.attrib.items() if k not in ("x", "width")},
                             {k: v for k, v in new.attrib.items() if k not in ("x", "width")})
        def right_edge(grid):
            return float(grid[-1].get("x")) + float(grid[-1].get("width"))
        left = float(previous[0].get("x"))
        self.assertAlmostEqual((right_edge(expanded) - left) / (right_edge(previous) - left),
                               gp.EXTENDED_GRID_RATIO, places=4)
        self.assertLessEqual(right_edge(expanded), int(extended.get("width")))

    def test_statistics_bar_and_divider_share_heatmap_boundary(self):
        font = gp.Typeface(ROOT / 'assets/fonts/FiraCode.ttf')
        ns = {"svg": "http://www.w3.org/2000/svg"}
        theme = gp.THEMES["dark"]
        for today in (date(2026, 12, 1), date(2026, 12, 25)):
            snapshot = gp.demo_snapshot(today)
            for width, options in ((gp.WIDTH, {}), (gp.WIDE_CONTRIBUTION_WIDTH, {"wide": True}),
                                   (gp.EXTENDED_CONTRIBUTION_WIDTH, {"extended": True})):
                with self.subTest(today=today, width=width):
                    stats = ElementTree.fromstring(gp.stats_card(theme, font, snapshot, canvas_width=width))
                    heatmap = ElementTree.fromstring(gp.graph_card(theme, font, snapshot, **options))
                    bar = [rect for rect in stats.findall("svg:rect", ns) if rect.get("y") == "302"]
                    last_cell = heatmap.findall("svg:rect", ns)[-6]
                    bar_edge = float(bar[-1].get("x")) + float(bar[-1].get("width"))
                    heatmap_edge = float(last_cell.get("x")) + float(last_cell.get("width"))
                    self.assertAlmostEqual(bar_edge, heatmap_edge, delta=.002)
                    self.assertEqual(stats.get("width"), heatmap.get("width"))
                    divider = stats.find("svg:path", ns)
                    self.assertEqual(divider.get("d"), f"M0 220H{round(gp.heatmap_layout(today, width).right, 3)}")
