import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlsplit


PUBLIC = Path(__file__).resolve().parents[1] / "public"


class StatsDashboardTests(unittest.TestCase):
    def test_game_asset_urls_are_versioned_across_the_import_graph(self):
        seen = set()
        versions = set()

        def asset(url):
            path = urlsplit(url).path
            versions.add(tuple(parse_qs(urlsplit(url).query).get("v", ())))
            if url in seen:
                return
            seen.add(url)
            source = (PUBLIC / path.lstrip("/")).read_text(encoding="utf-8")
            if path.endswith(".js"):
                for dep in re.findall(r"\bfrom\s+['\"](\./[^'\"]+)['\"]", source):
                    asset(urljoin(url, dep))

        for page, module in (("index", "portal"), ("hindi", "main"), ("marathi", "main")):
            html = (PUBLIC / f"{page}.html").read_text(encoding="utf-8")
            for path in ("/style.css", f"/js/{module}.js"):
                match = re.search(rf'(?:src|href)="({re.escape(path)}[^"]*)"', html)
                self.assertIsNotNone(match, (page, path))
                asset(match[1])
        self.assertNotIn((), versions, seen)
        self.assertEqual(len(versions), 1, seen)
        self.assertTrue({"/js/house.js", "/js/avatar.js", "/js/audio.js"} <= {urlsplit(u).path for u in seen})

    def test_selection_races_coverage_and_chart_labels(self):
        jsc = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/A/Helpers/jsc")
        runtime = shutil.which("node") or (str(jsc) if jsc.is_file() else None)
        if not runtime:
            self.skipTest("Requires Node or JavaScriptCore")
        html = (PUBLIC / "stats.html").read_text(encoding="utf-8")
        self.assertLess(html.index('id="playHighlights"'), html.index('id="kpis"'))
        dashboard = re.search(r"<script>(.*?)</script>", html, re.S)[1]
        with tempfile.TemporaryDirectory() as directory:
            harness = Path(directory) / "dashboard.js"
            harness.write_text(PRELUDE + dashboard + SCENARIOS, encoding="utf-8")
            result = subprocess.run([runtime, str(harness)], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("dashboard checks passed", result.stdout, result.stdout + result.stderr)


PRELUDE = r"""
const log = typeof print === "function" ? print : console.log;
function assert(ok, message) { if (!ok) throw new Error(message); }
if (typeof URLSearchParams === "undefined") {
  globalThis.URLSearchParams = class {
    constructor(value) { this.args = new Map((value.replace(/^\?/, "") || "").split("&")
      .filter(Boolean).map((bit) => bit.split("=").map(decodeURIComponent))); }
    get(key) { return this.args.get(key) ?? null; }
    set(key, value) { this.args.set(key, value); }
    delete(key) { this.args.delete(key); }
    toString() { return [...this.args].map((pair) => pair.map(encodeURIComponent).join("=")).join("&"); }
  };
  globalThis.URL = class {
    constructor(value) {
      const [, pathname, query = ""] = value.match(/^https:\/\/biggtoss\.test([^?]*)(?:\?(.*))?$/);
      this.pathname = pathname;
      this.searchParams = new URLSearchParams(query);
    }
    get search() { return "?" + this.searchParams; }
    get href() { return "https://biggtoss.test" + this.pathname + this.search; }
  };
}
globalThis.location = new URL("https://biggtoss.test/stats");
globalThis.history = { pushState(state, title, url) { globalThis.location = url; } };
const globalEvents = {};
globalThis.addEventListener = (name, listener) => { globalEvents[name] = listener; };
globalThis.setInterval = () => {};
globalThis.window = { devicePixelRatio: 1 };
const elements = new Map();
const rectangles = [], chartText = [];
const ctx = {
  setTransform() {}, clearRect() {}, beginPath() {}, moveTo() {}, lineTo() {}, stroke() {},
  fillRect(...args) { rectangles.push(args); },
  fillText(text, ...rest) { chartText.push(text); },
  measureText(text) { return { width: 7 * text.length }; },
};
function element() {
  const classes = new Set();
  return {
    textContent: "", innerHTML: "", hidden: true, clientWidth: 620, clientHeight: 220,
    children: [], events: {}, attrs: {},
    classList: {
      add(cls) { classes.add(cls); }, remove(cls) { classes.delete(cls); },
      toggle(cls, on) { on ? classes.add(cls) : classes.delete(cls); },
      contains(cls) { return classes.has(cls); },
    },
    getContext() { return ctx; },
    setAttribute(name, value) { this.attrs[name] = value; },
    addEventListener(name, fn) { this.events[name] = fn; },
    append(child) { this.children.push(child); },
    querySelectorAll() { return []; },
  };
}
const buttons = ["24h", "7d", "30d", "all"].map((w) => Object.assign(element(), { dataset: { w } }));
globalThis.document = {
  querySelector(selector) {
    if (!elements.has(selector)) elements.set(selector, element());
    return elements.get(selector);
  },
  querySelectorAll() { return buttons; },
  createElement() { return element(); },
};
const calls = [];
globalThis.fetch = (url, opts) => new Promise((resolve, reject) => {
  assert(opts.cache === "no-store", "stats reads must bypass cache");
  calls.push({ url, resolve, reject });
});
const flush = async () => { for (let i = 0; i < 12; i++) await Promise.resolve(); };
const response = (data) => ({ ok: true, json: async () => data });
const take = (url) => {
  const call = calls.shift();
  assert(call?.url === url, `expected request ${url}, saw ${call?.url}`);
  return call;
};
"""

SCENARIOS = r"""
const ts = (value) => Date.parse(value) / 1000;
const heldLaunch = ts("2026-12-03T08:30:00Z");
function payload(game_id, window, events) {
  return {
    game_id, window, events, pages: events, game_sessions: 3, distinct_players: 2,
    from: heldLaunch, to: heldLaunch, generated_at: heldLaunch + 7200,
    live: { online: 0 },
    play: {
      tracking: true, since: heldLaunch, visit_gap_min: 5, visits: 4, players: 3,
      new_players: 2, returning_players: 1, returning_pct: 33,
    },
  };
}
const clickWindow = (w) => buttons.find((b) => b.dataset.w === w).events.click();
const changeGame = (value) => $("#gameSelect").events.change({ target: { value } });

(async () => {
  take("/api/editions").resolve(response({
    hindi: { name: "Hindi", label: "Hindi S20" },
    marathi: { name: "Marathi", label: "Marathi S6", launched_at: heldLaunch },
    gujarati: { label: "Gujarati", ready: false },
  }));
  await flush();
  assert($("#gameSelect").children.length === 4 && $("#gameSelect").children[0].value === "all",
    "show All games first and include new registry games");
  assert($("#statsTitle").textContent === "All Games Stats", "the default dashboard should load all games");
  const all = payload("all", "all", 28);
  const heat = Array.from({ length: 7 }, () => Array(24).fill(0));
  heat[5][21] = 4;
  Object.assign(all.play, {
    game_id: "all", visits_with_play: 4, total_play: 510, avg_play: 127.5, median_play: 90,
    unavailable_games: ["Gujarati"],
    retention: { days: [
      { day: 2, returned: 1, eligible: 2, pct: 50 },
      { day: 7, returned: 0, eligible: 1, pct: 0 },
      { day: 15, returned: 0, eligible: 0, pct: null },
    ] },
    activity_heatmap: {
      weekdays: ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
      players: heat,
    },
  });
  all.editions = [{
    game_id: "hindi", label: "Hindi S20", pages: 3, distinct_visitors: 2, live_players: 1,
    launched_at: heldLaunch,
    play: { visits: 4, total_play: 510, returning_players: 1, returning_pct: 33 },
    retention: all.play.retention,
  }];
  take("/api/stats?game=all&window=all").resolve(response(all));
  await flush();
  assert($("#playDetails").hidden && $("#activeHourPanel").hidden && $("#livePanel").hidden, "all games hides cast detail, the hour chart, and live houses");
  assert($("#results").classList.contains("combined") && $("#kpis").innerHTML.indexOf("Total play time") < $("#kpis").innerHTML.indexOf("Repeat players"),
    "all games shows total play time in the summary above the later sections");
  assert(!$("#retentionSection").hidden && $("#retentionKpis").innerHTML.includes("D2 return"), "all games shows return days");
  assert($("#editionTable").innerHTML.includes("Hindi S20") && $("#heatmap").innerHTML.includes("Monday"),
    "all games shows the edition comparison and the Monday-to-Sunday heatmap");
  assert($("#heatmapHint").textContent.includes("21:00 IST"), "the heatmap clock is IST");
  const overview = $("#playHighlights").innerHTML;
  const metricOrder = ["Total play time", "Repeat players", "Avg play time", "Median play time"];
  assert(metricOrder.every((label, i) => overview.includes(label) &&
    (i === 0 || overview.indexOf(metricOrder[i - 1]) < overview.indexOf(label))), "order the four play metrics first");
  assert(overview.includes("<b>8m 30s</b>") && overview.includes("<b>1m 30s</b>"), "show combined durations");
  assert(!$("#playHighlightsNote").hidden && $("#playHighlightsNote").textContent.includes("Gujarati"), "label partial play tracking");
  assert(!$("#results").hidden && $("#foot").textContent.includes("28 traffic events"), "render combined stats");

  globalThis.location = new URL("https://biggtoss.test/marathi-stats?window=7d");
  globalEvents.popstate();
  assert($("#statsTitle").textContent === "Marathi S6 Stats", "legacy path should select Marathi");
  assert(buttons[1].attrs["aria-pressed"] === "true", "window query should select 7d");

  take("/api/stats?game=marathi&window=7d").resolve(response(payload("hindi", "7d", 91)));
  await flush();
  assert($("#results").hidden, "Hindi response cannot render under Marathi heading");
  take("/api/marathi/stats?window=7d").resolve(response(payload("marathi", "7d", 17)));
  await flush();
  assert(!$("#results").hidden && !$("#results").classList.contains("combined") && !$("#livePanel").hidden && $("#foot").textContent.includes("17 traffic events"), "legacy API should render Marathi with live houses");
  for (const label of ["Unique IPs connecting", "WebSocket connections"]) {
    assert($("#kpis").innerHTML.includes(label), `missing traffic label ${label}`);
  }
  for (const label of ["Play visits", "First-visit-only players"]) {
    assert($("#playKpis").innerHTML.includes(label), `missing play label ${label}`);
  }

  changeGame("gujarati");
  assert($("#results").hidden, "old stats must hide synchronously on a game switch");
  assert($("#statsTitle").textContent === "Gujarati Stats" && location.search === "?window=7d&game=gujarati",
    "new selection should update heading and URL");
  const old = take("/api/stats?game=gujarati&window=7d");
  clickWindow("30d");
  const scoped = payload("gujarati", "30d", 4);
  scoped.launched_at = heldLaunch;
  scoped.coverage = { from: heldLaunch, to: heldLaunch, window_to: scoped.generated_at };
  scoped.series = {
    hourly_active: { bucket_seconds: 21600, from: heldLaunch, to: scoped.generated_at },
    by_day: { bucket_seconds: 604800, from: heldLaunch, to: scoped.generated_at },
  };
  scoped.hourly_active = [{ t: "2026-12-03 06:00", users: 4, partial: true }];
  scoped.by_day = [{ t: "2026-11-27", users: 4, partial: true }];
  Object.assign(scoped.play, {
    visits: 1, players: 1, new_players: 0, returning_players: 1, returning_pct: 100,
    visits_with_play: 2, avg_play: 12.5, median_play: 12.5, total_play: 25,
    top_char: "Carry-in",
    characters: [{ char: "Carry-in", picks: 0, visits: 2, players: 2, play: 25 }],
    daily: [
      { t: "2026-12-03", players: 0, returning: 0, visits: 0, visits_with_play: 2, avg_play: 12.5, total_play: 25 },
      { t: "2026-12-02", players: 1, returning: 1, visits: 1, visits_with_play: 0, avg_play: 0, total_play: 0 },
    ],
  });
  chartText.length = 0;
  take("/api/stats?game=gujarati&window=30d").resolve(response(scoped));
  await flush();
  assert($("#otherTrafficPanel").hidden, "canonical scoped data should not show a second identical hourly chart");
  assert($("#activeHourHint").textContent.includes("6-hour UTC interval") && $("#dayHint").textContent.includes("7-day UTC interval"),
    "show actual coarsened bucket sizes for both chart series");
  assert($("#dayHint").textContent.includes("Faded bars") && chartText.includes("12-03") && !chartText.includes("11-27"),
    "a partial coarsened first bucket should not label the prelaunch date");
  assert($("#note").textContent.includes(fmt(scoped.generated_at)), "chart range ends after last matching traffic");
  assert($("#playHighlights").innerHTML.includes("<b>12.5s</b><span>Avg play time") &&
    $("#playHighlights").innerHTML.includes("<b>25s</b><span>Total play time") &&
    $("#playKpis").innerHTML.includes("<b>0</b><span>First-visit-only players") &&
    $("#playKpis").innerHTML.includes('<b class="txt">—</b><span>Most picked character'),
    "show actual durations and disjoint cohorts without deriving them from visit starts");
  assert($("#dailyTable").innerHTML.includes("Visit starts") &&
    $("#dailyTable").innerHTML.includes("Visits with time") &&
    $("#dailyTable").innerHTML.includes('<td class="num">0</td><td class="num">2</td><td class="num">12.5s</td>') &&
    $("#dailyTable").innerHTML.includes('<td class="num">0</td><td class="num">—</td><td class="num">0s</td>'),
    "carry-in can have play time without a visit start; a day without timed visits has no average");
  old.reject(new Error("stale error"));
  await flush();
  assert($("#status").textContent === "" && $("#foot").textContent.includes("4 traffic events"), "stale error changed current stats");

  clickWindow("all");
  let decode;
  take("/api/stats?game=gujarati&window=all").resolve({ ok: true, json: () => new Promise((resolve) => { decode = resolve; }) });
  await flush();
  globalThis.location = new URL("https://biggtoss.test/stats?edition=hindi&window=24h");
  globalEvents.popstate();
  assert($("#results").hidden && $("#statsTitle").textContent === "Hindi S20 Stats", "popstate should restore selection and hide old numbers");
  take("/api/stats?game=hindi&window=24h").resolve(response(payload("hindi", "24h", 13)));
  await flush();
  decode(payload("gujarati", "all", 78));
  await flush();
  assert($("#foot").textContent.includes("13 traffic events") && $("#status").textContent === "", "stale JSON overwrote current results");

  clickWindow("30d");
  const first30d = take("/api/stats?game=hindi&window=30d");
  clickWindow("24h");
  const abandoned24h = take("/api/stats?game=hindi&window=24h");
  clickWindow("30d");
  const second30d = take("/api/stats?game=hindi&window=30d");
  first30d.resolve(response(payload("hindi", "30d", 113)));
  abandoned24h.reject(new Error("abandoned selection"));
  await flush();
  assert($("#results").hidden && $("#status").textContent === "Loading stats…", "an older request for the same selection must not win");
  second30d.resolve(response(payload("hindi", "30d", 10)));
  await flush();
  assert(!$("#results").hidden && $("#foot").textContent.includes("10 traffic events"), "current request must win after a round trip");

  const hourly = chartSeries([
    { t: "2026-12-03 07:00", users: 0 },
    { t: "2026-12-03 08:00", users: 1 },
    { t: "2026-12-03 09:00", users: 1000 },
  ], 3600, { start: heldLaunch, end: heldLaunch + 3600, gaps: new Set() });
  assert(hourly.length === 2 && hourly[0].partial && hourly[1].partial, "clip prelaunch buckets and flag partial coverage");
  const missing = chartSeries([{ t: "2026-12-03", users: 0 }], 86400,
    { start: heldLaunch, end: heldLaunch + 3600, gaps: new Set(["2026-12-03"]) });
  assert(missing[0].value === null, "a known log gap is not zero traffic");
  const dense = fitBars(hourly, 1);
  assert(dense.bars[0].value === 1000 && dense.groupSize === 2, "dense chart should show peak, not sum");
  rectangles.length = 0;
  chartText.length = 0;
  drawBars(element(), hourly, "#fff");
  assert(rectangles[0][3] === 2 && rectangles[0][1] + rectangles[0][3] === 180, "min-height bar must end at zero baseline");
  const labels = chartText.filter((text) => text.includes(":"));
  assert(labels.length === 2 && new Set(labels).size === 2, "exactly two unique labels for two buckets");

  const day = 86400;
  const first = ts("2025-01-01T00:00:00Z");
  const rows = Array.from({ length: 180 }, (_, i) => {
    const bucket_start = first + i * 7 * day;
    return { t: new Date(bucket_start * 1000).toISOString().slice(0, 10), bucket_start, users: i === 0 || i === 179 ? 8 : 0 };
  });
  const gaps = new Set(rows.slice(9, 10).flatMap(({ bucket_start }) => Array.from({ length: 7 }, (_, i) =>
    new Date((bucket_start + i * day) * 1000).toISOString().slice(0, 10))));
  gaps.add(rows[25].t);
  const historical = chartSeries(rows, 7 * day, { start: first + 3600, end: rows[179].bucket_start + day, gaps });
  assert(historical.length === 180 && historical[0].partial && historical[179].partial,
    "keep both ends and quiet intervals in all-history charts");
  assert(historical[9].value === null && historical[10].value === 0 && !historical[10].partial &&
    historical[25].value === 0 && historical[25].partial,
    "distinguish a wholly missing bucket, genuine zero, and partially missing bucket");
  const narrow = element();
  narrow.clientWidth = 280;
  chartText.length = 0;
  const shown = drawBars(narrow, historical, "#fff");
  assert(shown.groupSize > 1 && shown.hasPartial && !shown.hasMissing,
    "a gap in a display group with other coverage is faded, not shown as a wholly missing bar");
  assert(chartText.includes(historical[0].label) && chartText.includes(historical[179].label),
    "show earliest and latest years on the axis even on a narrow screen");
  const grouped = fitBars(historical, 10);
  assert(grouped.bars[0].label === historical[0].label &&
    grouped.bars[grouped.bars.length - 1].last === historical[179].label,
    "grouping on a narrow screen must retain earliest and latest history");
  log("dashboard checks passed");
})().catch((error) => { log(`${error.message}\n${error.stack || ""}`); });
"""
