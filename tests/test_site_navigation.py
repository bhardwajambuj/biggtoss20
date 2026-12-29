import re
import unittest
from pathlib import Path

from tools.build_site_navigation import MENU_BLOCK, refresh_menu

PUBLIC = Path(__file__).resolve().parents[1] / "public"


class SiteNavigationTests(unittest.TestCase):
    def test_shared_menu_on_every_html_page(self):
        assets = set()
        destinations = {
            "/" if page.stem == "index" else f"/{page.stem}"
            for page in PUBLIC.glob("*.html")
            if page.stem not in {"404", "stats"}
        }
        for page in sorted(PUBLIC.glob("*.html")):
            with self.subTest(page=page.name):
                html = page.read_text(encoding="utf-8")
                self.assertEqual(html, refresh_menu(html, page), "Run tools/build_site_navigation.py")
                navs = re.findall(r'<nav class="site-nav" aria-label="Primary navigation">.*?</nav>', html, re.S)
                self.assertEqual(len(navs), 1)
                drawer = MENU_BLOCK.search(navs[0])
                self.assertIsNotNone(drawer)
                self.assertIn('<summary class="nav-icon" aria-label="Menu" title="Menu">', drawer[0])
                self.assertIn('<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">', drawer[0])
                hrefs = re.findall(r'<a href="([^"]+)"', drawer[0])
                self.assertCountEqual(hrefs, destinations)
                current = "/" if page.stem == "index" else f"/{page.stem}"
                self.assertEqual(
                    re.findall(r'<a href="([^"]+)" aria-current="page"', drawer[0]),
                    [current] if current in destinations else [],
                )
                self.assertNotIn("portal-nav-links", html)
                self.assertNotIn('class="nav-links"', navs[0])

                css = re.search(r'<link rel="stylesheet" href="(/nav\.css\?v=[^"]+)">', html)
                script = re.search(r'<script defer src="(/js/nav-menu\.js\?v=[^"]+)"></script>', html)
                self.assertIsNotNone(css)
                self.assertIsNotNone(script)
                assets.add((css[1], script[1]))
        self.assertEqual(len(assets), 1)

    def test_game_navigation_preserves_forced_touch_only_on_play_routes(self):
        editions = {"/hindi", "/marathi", "/kannada", "/telugu"}
        for filename, routes in (
            ("index.html", editions),
            ("hindi.html", {"/"} | editions),
            ("marathi.html", {"/"} | editions),
            ("kannada.html", {"/"} | editions),
            ("telugu.html", {"/"} | editions),
        ):
            with self.subTest(page=filename):
                html = (PUBLIC / filename).read_text(encoding="utf-8")
                drawer = MENU_BLOCK.search(html)[0]
                self.assertEqual(set(re.findall(r'<a href="([^"]+)"[^>]* data-keep-touch', drawer)), routes)
