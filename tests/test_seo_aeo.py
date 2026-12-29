"""Verification tests for Bigg Toss SEO and AEO assets and HTTP behavior."""

from __future__ import annotations

import asyncio
import html as html_lib
import json
import os
import re
import struct
import tempfile
import unittest
from unittest import mock
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "public"

PUBLIC_PAGES: list[tuple[str, str]] = [
    ("/", "index.html"),
    ("/hindi", "hindi.html"),
    ("/marathi", "marathi.html"),
    ("/kannada", "kannada.html"),
    ("/telugu", "telugu.html"),
    ("/how-to-play", "how-to-play.html"),
    ("/housemates", "housemates.html"),
    ("/rooms", "rooms.html"),
    ("/strategy", "strategy.html"),
    ("/faq", "faq.html"),
    ("/updates", "updates.html"),
    ("/about", "about.html"),
    ("/contact", "contact.html"),
    ("/privacy", "privacy.html"),
    ("/terms", "terms.html"),
]


def _canonical_url(route: str) -> str:
    return "https://biggtoss.com/" if route == "/" else f"https://biggtoss.com{route}"


class _DummyWriter:
    def __init__(self) -> None:
        self.buf = bytearray()
        self.closed = False

    def write(self, data: bytes) -> None:
        self.buf.extend(data)

    async def drain(self) -> None:
        await asyncio.sleep(0)

    def close(self) -> None:
        self.closed = True

    def parse_raw(self) -> tuple[str, list[tuple[str, str]], bytes]:
        head, _, body = bytes(self.buf).partition(b"\r\n\r\n")
        lines = head.decode("latin1").split("\r\n")
        status = lines[0]
        raw_hdrs: list[tuple[str, str]] = []
        for line in lines[1:]:
            if not line:
                continue
            k, _, v = line.partition(":")
            raw_hdrs.append((k.strip().lower(), v.strip()))
        return status, raw_hdrs, body

    def parse(self) -> tuple[str, dict[str, str], bytes]:
        status, raw_hdrs, body = self.parse_raw()
        hdrs: dict[str, str] = {}
        for k, v in raw_hdrs:
            hdrs[k] = v
        return status, hdrs, body


class SeoAeoAssetsTests(unittest.TestCase):
    def test_robots_txt_allows_search_and_ai_crawlers(self) -> None:
        text = (PUBLIC / "robots.txt").read_text(encoding="utf-8")
        self.assertIn("Sitemap: https://biggtoss.com/sitemap.xml", text)
        self.assertIn("Allow: /llms.txt", text)
        for bot in ("GPTBot", "OAI-SearchBot", "PerplexityBot", "ClaudeBot", "Google-Extended", "Applebot-Extended"):
            self.assertIn(f"User-agent: {bot}", text)
        for hidden in ("/stats", "/api/", "/healthz"):
            self.assertIn(f"Disallow: {hidden}", text)

    def test_robots_txt_allows_google_adsense_and_ai_crawlers(self) -> None:
        text = (PUBLIC / "robots.txt").read_text(encoding="utf-8")
        self.assertIn("Allow: /ads.txt", text)
        for bot in (
            "Googlebot",
            "Mediapartners-Google",
            "AdsBot-Google",
            "Google-Display-Ads-Bot",
            "GPTBot",
            "OAI-SearchBot",
            "ChatGPT-User",
            "PerplexityBot",
            "ClaudeBot",
            "Google-Extended",
            "Applebot-Extended",
        ):
            self.assertIn(f"User-agent: {bot}", text)
        for hidden in ("/stats", "/api/", "/healthz"):
            self.assertIn(f"Disallow: {hidden}", text)

    def test_sitemap_xml_is_valid(self) -> None:
        tree = ET.parse(PUBLIC / "sitemap.xml")
        root = tree.getroot()
        locs = [el.text for el in root.findall(".//{http://www.sitemaps.org/schemas/sitemap/0.9}loc")]
        self.assertIn("https://biggtoss.com/", locs)

    def test_sitemap_xml_lists_all_public_urls_and_excludes_private(self) -> None:
        sitemap_path = PUBLIC / "sitemap.xml"
        raw = sitemap_path.read_text(encoding="utf-8")
        tree = ET.parse(sitemap_path)
        root = tree.getroot()
        locs = [el.text for el in root.findall(".//{http://www.sitemaps.org/schemas/sitemap/0.9}loc")]
        expected = [_canonical_url(route) for route, _ in PUBLIC_PAGES]
        self.assertEqual(len(locs), len(expected))
        self.assertEqual(set(locs), set(expected))
        for forbidden in ("/stats", "/api/", "/healthz", "/404"):
            self.assertNotIn(forbidden, raw)
            for loc in locs:
                self.assertNotIn(forbidden, loc or "")

    def test_llms_txt_has_core_sections(self) -> None:
        text = (PUBLIC / "llms.txt").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("# Bigg Toss"))
        self.assertIn("https://biggtoss.com/", text)
        self.assertIn("Frequently Asked Questions", text)
        self.assertIn("Salman Khan", text)
        self.assertIn("Teapot Throne", text)

    def test_llms_txt_lists_all_public_urls_and_contact(self) -> None:
        text = (PUBLIC / "llms.txt").read_text(encoding="utf-8")
        for route, _ in PUBLIC_PAGES:
            self.assertIn(_canonical_url(route), text)
        self.assertIn("abvibelabs@gmail.com", text)

    def test_manifest_is_valid_json(self) -> None:
        data = json.loads((PUBLIC / "manifest.webmanifest").read_text(encoding="utf-8"))
        self.assertEqual(data["name"], "Bigg Toss")
        self.assertEqual(data["start_url"], "/")

    def test_index_html_seo_and_jsonld(self) -> None:
        html = (PUBLIC / "index.html").read_text(encoding="utf-8")
        self.assertIn('<link rel="canonical" href="https://biggtoss.com/">', html)
        self.assertIn('<meta name="robots" content="index, follow', html)
        self.assertNotIn("user-scalable=no", html)
        self.assertIn('<link rel="manifest" href="/manifest.webmanifest">', html)

        m = re.search(r'<script type="application/ld\+json">\s*(\{.*?\})\s*</script>', html, re.S)
        self.assertIsNotNone(m, "JSON-LD structured data must be present")
        data = json.loads(m.group(1))
        types = {node.get("@type") for node in data.get("@graph", [])}
        self.assertTrue({"WebSite", "VideoGame", "FAQPage"}.issubset(types), types)

        faq = next(n for n in data["@graph"] if n.get("@type") == "FAQPage")
        self.assertGreaterEqual(len(faq["mainEntity"]), 4)
        for q in faq["mainEntity"]:
            self.assertIn(q["name"], html)

    def test_all_public_pages_have_complete_seo_aeo_and_chrome(self) -> None:
        titles: dict[str, str] = {}
        descriptions: dict[str, str] = {}

        for route, filename in PUBLIC_PAGES:
            page_path = PUBLIC / filename
            self.assertTrue(page_path.is_file(), f"Missing public page: {filename}")
            html = page_path.read_text(encoding="utf-8")
            canonical = _canonical_url(route)

            # The playable routes share a short tab title; guide pages keep distinct titles.
            m_title = re.search(r"<title>(.*?)</title>", html, re.S)
            self.assertIsNotNone(m_title, f"{filename} missing <title>")
            title = html_lib.unescape(m_title.group(1).strip())
            self.assertTrue(title, f"{filename} has empty <title>")
            if route in {"/", "/hindi", "/marathi", "/kannada", "/telugu"}:
                self.assertEqual(title, "BiggToss", filename)
            else:
                self.assertNotEqual(title, "BiggToss", filename)
                self.assertNotIn(title, titles.values(), f"Duplicate <title> on {filename}: {title}")
            titles[filename] = title

            # Unique <meta name="description">
            m_desc = re.search(r'<meta\s+name="description"\s+content="([^"]+)"', html)
            self.assertIsNotNone(m_desc, f"{filename} missing meta description")
            desc = html_lib.unescape(m_desc.group(1).strip())
            self.assertTrue(desc, f"{filename} has empty meta description")
            self.assertNotIn(desc, descriptions.values(), f"Duplicate meta description on {filename}")
            descriptions[filename] = desc

            # Self-referencing canonical + indexable robots
            self.assertIn(f'<link rel="canonical" href="{canonical}">', html, filename)
            self.assertIn('<meta name="robots" content="index, follow', html, filename)

            # Open Graph & Twitter tags
            self.assertIn(f'<meta property="og:url" content="{canonical}">', html, filename)
            for og in ("og:site_name", "og:title", "og:description", "og:type", "og:image"):
                self.assertRegex(html, rf'<meta\s+property="{re.escape(og)}"\s+content="[^"]+"', filename)
            self.assertIn(f'<meta name="twitter:url" content="{canonical}">', html, filename)
            for tw in ("twitter:card", "twitter:title", "twitter:description", "twitter:image"):
                self.assertRegex(html, rf'<meta\s+name="{re.escape(tw)}"\s+content="[^"]+"', filename)

            # Valid JSON-LD
            ld_blocks = re.findall(
                r'<script\s+type="application/ld\+json">\s*(.*?)\s*</script>',
                html,
                re.S,
            )
            self.assertTrue(ld_blocks, f"{filename} missing JSON-LD script block")
            for block in ld_blocks:
                parsed = json.loads(block)
                self.assertEqual(parsed.get("@context"), "https://schema.org", filename)
                self.assertTrue(parsed.get("@graph") or parsed.get("@type"), filename)

            # Shared site navigation and footer chrome
            self.assertIn('<nav class="site-nav"', html, filename)
            m_footer = re.search(r'<footer\s+class="site-footer".*?</footer>', html, re.S)
            self.assertIsNotNone(m_footer, f"{filename} missing <footer class=\"site-footer\">")
            footer_html = m_footer.group(0)
            for req_link in ("/privacy", "/terms", "/about", "/contact"):
                self.assertIn(f'href="{req_link}"', footer_html, f"{filename} footer missing {req_link}")
            self.assertIn("abvibelabs@gmail.com", footer_html, f"{filename} footer missing contact email")

        self.assertEqual(len(titles), len(PUBLIC_PAGES))
        self.assertEqual(len(descriptions), len(PUBLIC_PAGES))

    def test_shared_nav_and_footer_offer_both_houses(self) -> None:
        for _, filename in PUBLIC_PAGES:
            html = (PUBLIC / filename).read_text(encoding="utf-8")
            nav = re.search(r'<nav class="site-nav".*?</nav>', html, re.S)
            footer = re.search(r'<footer\s+class="site-footer".*?</footer>', html, re.S)
            for block, label in ((nav, "site-nav"), (footer, "site-footer")):
                self.assertIsNotNone(block, f"{filename} missing {label}")
                for lobby in ("/hindi", "/marathi"):
                    self.assertIn(f'href="{lobby}"', block.group(0), f"{filename} {label} missing {lobby}")

    def test_guide_asset_refs_are_versioned(self) -> None:
        for _, filename in PUBLIC_PAGES:
            html = (PUBLIC / filename).read_text(encoding="utf-8")
            for ref in re.findall(r'(?:src|href)="(/guides/a[134]/[^"]+)"', html):
                self.assertRegex(ref, r"\?v=[\w.-]+$", f"{filename}: {ref}")

    def _svg_text_px(self, path: Path, rendered_width: float) -> float:
        root = ET.parse(path).getroot()
        view_width = float(root.get("viewBox").split()[2])
        sizes = [float(el.get("font-size")) for el in root.iter() if el.get("font-size")]
        self.assertTrue(sizes, path.name)
        return min(sizes) * rendered_width / view_width

    def test_homepage_previews_readable_on_phones(self) -> None:
        # 320px viewport: 288px content minus figure padding and border.
        for name in ("hindi-house.svg", "marathi-house.svg"):
            self.assertGreaterEqual(self._svg_text_px(PUBLIC / "guides" / "a1" / name, 260), 12, name)
        html = (PUBLIC / "index.html").read_text(encoding="utf-8")
        for edition in ("hindi", "marathi"):
            fig = re.search(rf'<figure>\s*<img src="/guides/a1/{edition}-house\.svg.*?</figure>', html, re.S)
            self.assertIsNotNone(fig, edition)
            self.assertIn(f'class="a1-map-link" href="/rooms#{edition}"', fig.group(0))

    def test_guide_diagrams_scroll_locally_at_legible_size(self) -> None:
        for page, css, names in (
            ("strategy.html", "a3/strategy.css", ("a3/bag-vs-throne-timeline.svg",)),
            ("how-to-play.html", "a4/guide.css",
             ("a4/desktop-controls.svg", "a4/phone-controls.svg", "a4/combo-timeline.svg")),
        ):
            html = (PUBLIC / page).read_text(encoding="utf-8")
            min_width = re.search(r"-scroll img \{\s*min-width: (\d+)px", (PUBLIC / "guides" / css).read_text())
            self.assertIsNotNone(min_width, css)
            for name in names:
                self.assertRegex(html, rf'<div class="a[34]-scroll" role="region" tabindex="0" aria-label="[^"]+">'
                                       rf'\s*<img src="/guides/{re.escape(name)}\?v=', name)
                self.assertIn(f'href="/guides/{name}?v=', html, f"{name} full-size link")
                px = self._svg_text_px(PUBLIC / "guides" / name, int(min_width.group(1)))
                self.assertGreaterEqual(px, 10, name)

    def test_sitemap_lastmod_not_older_than_page_date_modified(self) -> None:
        ns = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
        root = ET.parse(PUBLIC / "sitemap.xml").getroot()
        lastmod = {u.findtext(f"{ns}loc"): u.findtext(f"{ns}lastmod") for u in root.findall(f"{ns}url")}
        for route, filename in PUBLIC_PAGES:
            html = (PUBLIC / filename).read_text(encoding="utf-8")
            for modified in re.findall(r'"dateModified":\s*"([\d-]+)"', html):
                self.assertGreaterEqual(lastmod[_canonical_url(route)], modified, filename)

    def test_privacy_html_has_adsense_and_data_disclosures(self) -> None:
        html = (PUBLIC / "privacy.html").read_text(encoding="utf-8")
        for token in (
            "adssettings.google.com",
            "aboutads.info",
            "bt-pid",
            "bt-mute",
            "Google Fonts",
            "Caddy",
        ):
            self.assertIn(token, html, f"privacy.html missing required disclosure: {token}")
        self.assertIn("access logs", html.lower())
        self.assertTrue(
            "TCF v2.3" in html or "CMP" in html,
            "privacy.html must disclose TCF v2.3 or CMP consent management",
        )

    def test_index_html_clean_markup_and_valid_png_icons(self) -> None:
        html = (PUBLIC / "index.html").read_text(encoding="utf-8")
        self.assertNotIn('id="curtain"', html)
        self.assertNotIn("#curtain", html)
        self.assertNotIn('href="#"', html)
        game_stylesheet = r'<link rel="stylesheet" href="/style\.css\?v=[\w.-]+">'
        self.assertRegex(html, game_stylesheet)
        self.assertRegex(html, r'<script type="module" src="/js/portal\.js\?v=[\w.-]+">')
        for game_page in ("hindi.html", "marathi.html"):
            game_html = (PUBLIC / game_page).read_text(encoding="utf-8")
            self.assertRegex(game_html, game_stylesheet, game_page)
            self.assertRegex(game_html, r'<script type="module" src="/js/main\.js\?v=[\w.-]+">', game_page)
        self.assertIn('href="/icon-180.png"', html)
        self.assertIn('href="/icon-192.png"', html)

        expected_pngs = [
            ("icon-180.png", 180, 180),
            ("icon-192.png", 192, 192),
            ("icon-512.png", 512, 512),
        ]
        for name, exp_w, exp_h in expected_pngs:
            icon_path = PUBLIC / name
            self.assertTrue(icon_path.is_file(), f"Missing PNG icon: {name}")
            raw = icon_path.read_bytes()
            self.assertTrue(raw.startswith(b"\x89PNG\r\n\x1a\n"), f"{name} is not a valid PNG")
            w, h = struct.unpack(">II", raw[16:24])
            self.assertEqual((w, h), (exp_w, exp_h), f"{name} has unexpected dimensions {(w, h)}")

        manifest = json.loads((PUBLIC / "manifest.webmanifest").read_text(encoding="utf-8"))
        icons = manifest.get("icons", [])
        by_src = {ic["src"]: ic for ic in icons}
        self.assertIn("/icon-192.png", by_src)
        self.assertEqual(by_src["/icon-192.png"]["sizes"], "192x192")
        self.assertEqual(by_src["/icon-192.png"]["type"], "image/png")
        self.assertIn("/icon-512.png", by_src)
        self.assertEqual(by_src["/icon-512.png"]["sizes"], "512x512")
        self.assertEqual(by_src["/icon-512.png"]["type"], "image/png")
        for ic in icons:
            rel = ic["src"].lstrip("/")
            self.assertTrue((PUBLIC / rel).is_file(), f"Manifest icon missing on disk: {ic['src']}")

    def test_faq_html_jsonld_has_at_least_10_qas_and_matches_visible_html(self) -> None:
        html = (PUBLIC / "faq.html").read_text(encoding="utf-8")
        m = re.search(r'<script type="application/ld\+json">\s*(\{.*?\})\s*</script>', html, re.S)
        self.assertIsNotNone(m, "faq.html missing JSON-LD")
        data = json.loads(m.group(1))
        faq = next((n for n in data.get("@graph", []) if n.get("@type") == "FAQPage"), None)
        self.assertIsNotNone(faq, "faq.html JSON-LD missing FAQPage node")
        entities = faq.get("mainEntity", [])
        self.assertGreaterEqual(len(entities), 10)

        visible_html = html_lib.unescape(re.sub(r"<script\b[^>]*>.*?</script>", "", html, flags=re.S | re.I))
        for q in entities:
            question_text = q["name"]
            self.assertIn(question_text, visible_html, f"FAQ JSON-LD question missing from visible HTML: {question_text}")

    def test_stats_html_is_noindex(self) -> None:
        html = (PUBLIC / "stats.html").read_text(encoding="utf-8")
        self.assertIn('<meta name="robots" content="noindex">', html)


FORCED_TOUCH_PRELUDE = r"""
const log = typeof print === "function" ? print : console.log;
function assert(ok, message) { if (!ok) throw new Error(message); }
if (typeof URLSearchParams === "undefined") {
  globalThis.URLSearchParams = class {
    constructor(value) { this.keys = (value.replace(/^\?/, "") || "").split("&").filter(Boolean)
      .map((bit) => decodeURIComponent(bit.split("=")[0])); }
    has(key) { return this.keys.includes(key); }
  };
}
const link = (pathname) => ({ pathname, href: pathname });
const noop = () => {};
globalThis.setInterval = noop;
globalThis.fetch = () => Promise.reject(new Error("offline"));
function run(search, page, check) {
  globalThis.location = { search };
  const cards = { "#chooseHindi": link("/hindi"), "#chooseMarathi": link("/marathi") };
  const pill = link(page === "hindi" ? "/marathi" : "/hindi");
  const home = [link("/"), link("/")]; // Shared lobby/Switch link and the in-game link.
  const editions = [link("/hindi"), link("/marathi")];
  const classes = new Set();
  const listeners = {};
  globalThis.addEventListener = (name, fn) => { listeners[name] = fn; };
  globalThis.document = {
    documentElement: { classList: { add(cls) { classes.add(cls); } } },
    querySelector() { return null; },
    querySelectorAll(selector) {
      if (selector === "[data-keep-touch]") return [pill, ...home, ...editions];
      return selector.split(",").map((s) => cards[s.trim()]).filter(Boolean);
    },
  };
  (page === "portal" ? runPortal : runLobby[page])();
  if (listeners.DOMContentLoaded) listeners.DOMContentLoaded();
  check({ cards, pill, home, editions, classes });
}
"""

FORCED_TOUCH_SCENARIOS = r"""
run("?mobile=1&h=ABCDE&utm_source=x", "portal", ({ cards }) => {
  assert(cards["#chooseHindi"].href === "/hindi?mobile=1", "Hindi card: " + cards["#chooseHindi"].href);
  assert(cards["#chooseMarathi"].href === "/marathi?mobile=1", "Marathi card: " + cards["#chooseMarathi"].href);
});
for (const search of ["", "?h=ABCDE", "?utm_source=x"]) {
  run(search, "portal", ({ cards }) => {
    assert(cards["#chooseHindi"].href === "/hindi" && cards["#chooseMarathi"].href === "/marathi",
           "cards changed without mobile for " + JSON.stringify(search));
  });
}
for (const page of ["hindi", "marathi"]) {
  const other = page === "hindi" ? "/marathi" : "/hindi";
  run("?h=ABCDE&mobile=1&utm_source=x", page, ({ pill, home, editions, classes }) => {
    assert(classes.has("mobile"), page + " lobby did not force touch");
    assert(pill.href === other + "?mobile=1", page + " switch pill: " + pill.href);
    assert(home.every(a => a.href === "/?mobile=1"), page + " home links dropped touch mode");
    assert(editions.every(a => a.href === a.pathname + "?mobile=1"), page + " edition links dropped touch mode");
  });
  run("?h=ABCDE", page, ({ pill, home, classes }) => {
    assert(!classes.has("mobile") && pill.href === other, page + " lobby changed without mobile");
    assert(home.every(a => a.href === "/"), page + " normal home links should not force touch mode");
  });
}
log("forced touch checks passed");
"""


class ForcedTouchForwardingTests(unittest.TestCase):
    """Runs the real portal script and lobby head script against a stub DOM."""

    def test_only_forced_touch_is_forwarded_between_home_and_editions(self) -> None:
        import shutil
        import subprocess

        jsc = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/A/Helpers/jsc")
        runtime = shutil.which("node") or (str(jsc) if jsc.is_file() else None)
        if not runtime:
            self.skipTest("Requires Node or JavaScriptCore")

        portal = (PUBLIC / "js" / "portal.js").read_text(encoding="utf-8")
        imports = re.findall(r"^import\s*\{([^}]*)\}\s*from\s*['\"][^'\"]+['\"];?\s*$", portal, re.M)
        self.assertTrue(imports, "portal.js imports changed; update the stubs")
        stubs = "".join(f"const {name.strip()} = noop;\n" for group in imports for name in group.split(","))
        portal_body = re.sub(r"^import\s.*$", "", portal, flags=re.M)
        self.assertNotIn("import ", portal_body)

        lobbies = []
        for page in ("hindi", "marathi"):
            html = (PUBLIC / f"{page}.html").read_text(encoding="utf-8")
            head_script = re.search(r"<script>(.*?)</script>", html.split("</head>")[0], re.S)
            self.assertIsNotNone(head_script, page)
            self.assertEqual(html.count('class="home-link nav-icon" href="/" data-keep-touch aria-label="Home"'), 2)
            lobbies.append(f"{page}() {{ {head_script.group(1)} }}")

        source = (FORCED_TOUCH_PRELUDE
                  + "function runPortal() {\n" + stubs + portal_body + "\n}\n"
                  + "const runLobby = {\n" + ",\n".join(lobbies) + "\n};\n"
                  + FORCED_TOUCH_SCENARIOS)
        with tempfile.TemporaryDirectory() as directory:
            harness = Path(directory) / "forced_touch.js"
            harness.write_text(source, encoding="utf-8")
            result = subprocess.run([runtime, str(harness)], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("forced touch checks passed", result.stdout, result.stdout + result.stderr)


class ServerSeoHeadersTests(unittest.TestCase):
    def setUp(self) -> None:
        import server

        self.server = server
        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        self._empty_log = Path(self._tmpdir.name) / "empty.jsonl"
        self._empty_log.write_text("", encoding="utf-8")

        self._old_log = server.ACCESS_LOG
        self._old_stats_db = server.STATS_DB
        self._old_cache = dict(server._stats_cache)
        server.ACCESS_LOG = str(self._empty_log)
        server.STATS_DB = ""
        server._stats_cache.clear()
        self.addCleanup(self._restore)

    def _restore(self) -> None:
        self.server._close_stats_store()
        self.server.ACCESS_LOG = self._old_log
        self.server.STATS_DB = self._old_stats_db
        self.server._stats_cache.clear()
        self.server._stats_cache.update(self._old_cache)

    def test_serves_llms_txt_and_etag_304(self) -> None:
        import server

        w1 = _DummyWriter()
        server.serve_static(w1, "GET", "/llms.txt", {})
        status, hdrs, body = w1.parse()
        self.assertEqual(status, "HTTP/1.1 200 OK")
        self.assertIn("text/plain", hdrs["content-type"])
        self.assertIn(b"# Bigg Toss", body)
        self.assertIn("etag", hdrs)

        w2 = _DummyWriter()
        server.serve_static(w2, "GET", "/llms.txt", {"if-none-match": hdrs["etag"]})
        status2, _, body2 = w2.parse()
        self.assertEqual(status2, "HTTP/1.1 304 Not Modified")
        self.assertEqual(body2, b"")

    def test_stats_and_healthz_send_x_robots_noindex(self) -> None:
        import server

        for path in ("/stats", "/healthz"):
            w = _DummyWriter()
            server.serve_static(w, "GET", path, {})
            status, hdrs, _ = w.parse()
            self.assertEqual(status, "HTTP/1.1 200 OK")
            self.assertIn("noindex", hdrs.get("x-robots-tag", ""))

    def test_clean_extensionless_routes_return_200_etag_and_304(self) -> None:
        clean_routes = [route for route, _ in PUBLIC_PAGES if route != "/"]
        self.assertEqual(len(clean_routes), len(PUBLIC_PAGES) - 1)
        for route in clean_routes:
            w1 = _DummyWriter()
            self.server.serve_static(w1, "GET", route, {})
            status, hdrs, body = w1.parse()
            self.assertEqual(status, "HTTP/1.1 200 OK", route)
            self.assertIn("text/html", hdrs["content-type"], route)
            self.assertEqual(hdrs.get("cache-control"), "no-cache", route)
            self.assertIn("etag", hdrs, route)
            self.assertIn(b"<!doctype html>", body.lower(), route)

            w2 = _DummyWriter()
            self.server.serve_static(w2, "GET", route, {"if-none-match": hdrs["etag"]})
            status2, _, body2 = w2.parse()
            self.assertEqual(status2, "HTTP/1.1 304 Not Modified", route)
            self.assertEqual(body2, b"", route)

        for asset in ("/style.css", "/pages.css", "/manifest.webmanifest", "/icon-192.png", "/data/world.json"):
            wa = _DummyWriter()
            self.server.serve_static(wa, "GET", asset, {})
            st_a, hdrs_a, _ = wa.parse()
            self.assertEqual(st_a, "HTTP/1.1 200 OK", asset)
            self.assertEqual(hdrs_a.get("cache-control"), "public, max-age=3600", asset)

    def test_301_canonical_redirects_and_query_preservation(self) -> None:
        cases = [
            ("/index.html", "", "/"),
            ("/privacy.html", "", "/privacy"),
            ("/privacy/", "", "/privacy"),
            ("/about.html", "", "/about"),
            ("/about/", "", "/about"),
            ("/index.html", "h=ABC", "/?h=ABC"),
            ("/privacy.html", "ref=nav", "/privacy?ref=nav"),
            ("/privacy/", "utm=1", "/privacy?utm=1"),
        ]
        for path, query, expected_loc in cases:
            w = _DummyWriter()
            headers = {"x-bt-query": query} if query else {}
            self.server.serve_static(w, "GET", path, headers)
            status, hdrs, body = w.parse()
            self.assertEqual(status, "HTTP/1.1 301 Moved Permanently", f"{path}?{query}")
            self.assertEqual(hdrs.get("location"), expected_loc, f"{path}?{query}")
            self.assertEqual(body, b"")

        # Also verify end-to-end query preservation through async handle()
        async def _run_redirect():
            reader = asyncio.StreamReader()
            reader.feed_data(b"GET /index.html?h=ABC HTTP/1.1\r\nHost: biggtoss.com\r\n\r\n")
            reader.feed_eof()
            writer = _DummyWriter()
            await self.server.handle(reader, writer)
            return writer.parse()

        status, hdrs, _ = asyncio.run(_run_redirect())
        self.assertEqual(status, "HTTP/1.1 301 Moved Permanently")
        self.assertEqual(hdrs.get("location"), "/?h=ABC")

    def test_stats_variants_return_200_with_noindex_nofollow(self) -> None:
        for path in ("/stats", "/stats/", "/stats.html"):
            w = _DummyWriter()
            self.server.serve_static(w, "GET", path, {})
            status, hdrs, body = w.parse()
            self.assertEqual(status, "HTTP/1.1 200 OK", path)
            self.assertIn("text/html", hdrs["content-type"], path)
            self.assertEqual(hdrs.get("x-robots-tag"), "noindex, nofollow", path)
            self.assertIn(b"BIGG", body, path)

    def test_missing_route_returns_branded_404_noindex_and_no_adsense(self) -> None:
        with mock.patch.dict(os.environ, {"ADSENSE_PUB_ID": "ca-pub-1234567890123456"}):
            for path in ("/does-not-exist", "/404", "/404/", "/404.html"):
                w = _DummyWriter()
                self.server.serve_static(w, "GET", path, {})
                status, hdrs, body = w.parse()
                self.assertEqual(status, "HTTP/1.1 404 Not Found", path)
                self.assertIn("text/html", hdrs["content-type"], path)
                self.assertEqual(hdrs.get("x-robots-tag"), "noindex, nofollow", path)
                self.assertIn(b"Bigg Toss", body, path)
                self.assertIn(b"404", body, path)
                self.assertNotIn(b"google-adsense-account", body.lower(), path)
                self.assertNotIn(b"ca-pub-", body.lower(), path)

    def test_path_traversal_returns_404(self) -> None:
        for path in ("/%2e%2e/server.py", "/../server.py", "/..%2fserver.py", "/%2e%2e%2fserver.py"):
            w = _DummyWriter()
            self.server.serve_static(w, "GET", path, {})
            status, _, body = w.parse()
            self.assertEqual(status, "HTTP/1.1 404 Not Found", path)
            self.assertNotIn(b"def serve_static", body, path)

    def _request_via_handle(self, target: str) -> tuple[str, dict[str, str], bytes]:
        async def _run():
            reader = asyncio.StreamReader()
            reader.feed_data(f"GET {target} HTTP/1.1\r\nHost: biggtoss.com\r\n\r\n".encode("latin1"))
            reader.feed_eof()
            writer = _DummyWriter()
            await self.server.handle(reader, writer)
            return writer.parse()

        return asyncio.run(_run())

    def test_non_canonical_stats_and_404_bypasses_return_404_without_adsense(self) -> None:
        with mock.patch.dict(os.environ, {"ADSENSE_PUB_ID": "ca-pub-1234567890123456"}):
            stats_bypasses = (
                "/./stats.html",
                "/foo/../stats.html",
                "/%2e/stats.html",
                "/%2fstats.html",
                "//stats.html",
            )
            for path in stats_bypasses:
                w = _DummyWriter()
                self.server.serve_static(w, "GET", path, {})
                status, hdrs, body = w.parse()
                self.assertEqual(status, "HTTP/1.1 404 Not Found", f"serve_static {path}")
                self.assertEqual(hdrs.get("x-robots-tag"), "noindex, nofollow", f"serve_static {path}")
                self.assertNotIn(b"google-adsense-account", body.lower(), f"serve_static {path}")
                self.assertNotIn(b"ca-pub-", body.lower(), f"serve_static {path}")

                st_h, hdrs_h, body_h = self._request_via_handle(path)
                self.assertEqual(st_h, "HTTP/1.1 404 Not Found", f"handle {path}")
                self.assertEqual(hdrs_h.get("x-robots-tag"), "noindex, nofollow", f"handle {path}")
                self.assertNotIn(b"google-adsense-account", body_h.lower(), f"handle {path}")
                self.assertNotIn(b"ca-pub-", body_h.lower(), f"handle {path}")

            error_page_variants = (
                "/./404.html",
                "/%2e/404.html",
                "/404.html",
                "//404.html",
            )
            for path in error_page_variants:
                w = _DummyWriter()
                self.server.serve_static(w, "GET", path, {})
                status, hdrs, body = w.parse()
                self.assertEqual(status, "HTTP/1.1 404 Not Found", f"serve_static {path}")
                self.assertEqual(hdrs.get("x-robots-tag"), "noindex, nofollow", f"serve_static {path}")
                self.assertNotIn(b"google-adsense-account", body.lower(), f"serve_static {path}")
                self.assertNotIn(b"ca-pub-", body.lower(), f"serve_static {path}")

                st_h, hdrs_h, body_h = self._request_via_handle(path)
                self.assertEqual(st_h, "HTTP/1.1 404 Not Found", f"handle {path}")
                self.assertEqual(hdrs_h.get("x-robots-tag"), "noindex, nofollow", f"handle {path}")
                self.assertNotIn(b"google-adsense-account", body_h.lower(), f"handle {path}")
                self.assertNotIn(b"ca-pub-", body_h.lower(), f"handle {path}")

            duplicate_url_variants = (
                "/./privacy.html",
                "/./index.html",
                "//does-not-exist",
            )
            for path in duplicate_url_variants:
                w = _DummyWriter()
                self.server.serve_static(w, "GET", path, {})
                status, hdrs, body = w.parse()
                self.assertEqual(status, "HTTP/1.1 404 Not Found", f"serve_static {path}")
                self.assertEqual(hdrs.get("x-robots-tag"), "noindex, nofollow", f"serve_static {path}")
                self.assertNotIn(b"google-adsense-account", body.lower(), f"serve_static {path}")
                self.assertNotIn(b"ca-pub-", body.lower(), f"serve_static {path}")

                st_h, hdrs_h, body_h = self._request_via_handle(path)
                self.assertEqual(st_h, "HTTP/1.1 404 Not Found", f"handle {path}")
                self.assertEqual(hdrs_h.get("x-robots-tag"), "noindex, nofollow", f"handle {path}")
                self.assertNotIn(b"google-adsense-account", body_h.lower(), f"handle {path}")
                self.assertNotIn(b"ca-pub-", body_h.lower(), f"handle {path}")

    def test_adsense_pub_id_activation_and_exclusions(self) -> None:
        live_pub = "ca-pub-6778354004276731"
        expected_meta = f'<meta name="google-adsense-account" content="{live_pub}">'.encode("utf-8")
        expected_script = (
            f'https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client={live_pub}'
        ).encode("utf-8")

        # Static public/ads.txt exists and serves 200 text/plain with authorized seller line
        self.assertTrue((PUBLIC / "ads.txt").is_file(), "public/ads.txt must exist")
        w_ads = _DummyWriter()
        self.server.serve_static(w_ads, "GET", "/ads.txt", {})
        status, hdrs, body = w_ads.parse()
        self.assertEqual(status, "HTTP/1.1 200 OK")
        self.assertIn("text/plain", hdrs["content-type"])
        self.assertEqual(body.decode("utf-8").strip(), "google.com, pub-6778354004276731, DIRECT, f08c47fec0942fa0")

        # All 11 indexable public pages include AdSense script + meta tag (without duplication)
        for path, _ in PUBLIC_PAGES:
            w = _DummyWriter()
            self.server.serve_static(w, "GET", path, {})
            st, _, b = w.parse()
            self.assertEqual(st, "HTTP/1.1 200 OK", path)
            self.assertIn(expected_script, b, path)
            self.assertIn(expected_meta, b, path)
            self.assertEqual(b.lower().count(b"google-adsense-account"), 1, path)

        # Even if ADSENSE_PUB_ID is also set in env, public pages never duplicate meta and
        # non-public / utility / error routes must NEVER include AdSense tags or script
        with mock.patch.dict(os.environ, {"ADSENSE_PUB_ID": "ca-pub-1234567890123456"}):
            w_home = _DummyWriter()
            self.server.serve_static(w_home, "GET", "/", {})
            _, _, b_home = w_home.parse()
            self.assertEqual(b_home.lower().count(b"google-adsense-account"), 1)

            for path in ("/stats", "/stats.html", "/healthz", "/api/stats", "/404-missing"):
                w = _DummyWriter()
                self.server.serve_static(w, "GET", path, {})
                _, _, b = w.parse()
                self.assertNotIn(b"adsbygoogle.js", b.lower(), path)
                self.assertNotIn(b"google-adsense-account", b.lower(), path)
                self.assertNotIn(b"ca-pub-", b.lower(), path)

        # Invalid ADSENSE_PUB_ID is rejected safely by helper
        with mock.patch.dict(os.environ, {"ADSENSE_PUB_ID": "not-valid-pub"}):
            self.assertEqual(self.server._adsense_pub_id(), (None, None))

    def test_api_stats_emits_single_cache_control_no_store_header(self) -> None:
        # Via serve_static()
        w1 = _DummyWriter()
        self.server.serve_static(w1, "GET", "/api/stats", {})
        status1, raw_hdrs1, _ = w1.parse_raw()
        self.assertEqual(status1, "HTTP/1.1 200 OK")
        cc1 = [v for k, v in raw_hdrs1 if k == "cache-control"]
        self.assertEqual(cc1, ["no-store"], f"Expected single Cache-Control: no-store, got {cc1}")

        # Via async handle()
        async def _run():
            reader = asyncio.StreamReader()
            reader.feed_data(b"GET /api/stats?window=24h HTTP/1.1\r\nHost: biggtoss.com\r\n\r\n")
            reader.feed_eof()
            writer = _DummyWriter()
            await self.server.handle(reader, writer)
            return writer.parse_raw()

        status2, raw_hdrs2, _ = asyncio.run(_run())
        self.assertEqual(status2, "HTTP/1.1 200 OK")
        cc2 = [v for k, v in raw_hdrs2 if k == "cache-control"]
        self.assertEqual(cc2, ["no-store"], f"Expected single Cache-Control: no-store, got {cc2}")


class _DummyTransport:
    def get_write_buffer_size(self) -> int:
        return 0


class _DummyWsWriter:
    def __init__(self) -> None:
        self.transport = _DummyTransport()
        self.sent: list[bytes] = []
        self.closed = False

    def write(self, data: bytes) -> None:
        self.sent.append(data)

    def close(self) -> None:
        self.closed = True


class UgcAndPrivacyHardeningTests(unittest.TestCase):
    def setUp(self) -> None:
        import server

        self.server = server
        self._old_houses = dict(server.HOUSES)
        self._old_clients = set(server.CLIENTS)
        server.HOUSES.clear()
        server.CLIENTS.clear()
        self.addCleanup(self._restore)

    def _restore(self) -> None:
        self.server.HOUSES.clear()
        self.server.HOUSES.update(self._old_houses)
        self.server.CLIENTS.clear()
        self.server.CLIENTS.update(self._old_clients)

    def test_client_join_ignores_supplied_nick(self) -> None:
        with mock.patch("playlog.start", return_value=None), mock.patch("playlog.end"):
            c_priv = self.server.Client(None, _DummyWsWriter())
            c_priv.join({
                "t": "join",
                "c": self.server.CAST_IDS[0],
                "house": "PRV99",
                "nick": "<script>alert(1)</script>CustomNick",
            })
            self.assertIsNotNone(c_priv.ent)
            self.assertEqual(c_priv.ent.nick, "")
            self.assertEqual(c_priv.house.roster()["e"][c_priv.ent.i][1], "")
            c_priv.leave()

            c_pub = self.server.Client(None, _DummyWsWriter())
            c_pub.join({
                "t": "join",
                "c": self.server.CAST_IDS[1],
                "nick": "InjectedName",
            })
            self.assertIsNotNone(c_pub.ent)
            self.assertEqual(c_pub.ent.nick, "")
            self.assertEqual(c_pub.house.roster()["e"][c_pub.ent.i][1], "")
            c_pub.leave()

    def test_live_snapshot_masks_private_room_codes_and_keeps_public_intact(self) -> None:
        pub_house = self.server.House("PUB42", public=True)
        priv_house = self.server.House("SEC99", public=False)

        c1 = self.server.Client(None, _DummyWsWriter())
        c1.house = pub_house
        c1.ent = pub_house.ents[0]
        pub_house.ents[0].client = c1
        pub_house.clients.add(c1)

        c2 = self.server.Client(None, _DummyWsWriter())
        c2.house = priv_house
        c2.ent = priv_house.ents[1]
        priv_house.ents[1].client = c2
        priv_house.clients.add(c2)

        self.server.HOUSES["PUB42"] = pub_house
        self.server.HOUSES["SEC99"] = priv_house
        self.server.CLIENTS.update({c1, c2})

        snap = self.server.live_snapshot()
        self.assertEqual(snap["online"], 2)
        self.assertEqual(snap["houses"], 2)

        by_public = {h["public"]: h for h in snap["active_houses"]}
        self.assertEqual(by_public[True]["code"], "PUB42")
        self.assertEqual(by_public[False]["code"], "SE***")
        self.assertNotIn("SEC99", json.dumps(snap))


if __name__ == "__main__":
    unittest.main()
