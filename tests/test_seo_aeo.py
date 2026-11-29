"""Verification tests for Bigg Toss SEO and AEO assets and HTTP behavior."""

from __future__ import annotations

import json
import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "public"


class _DummyWriter:
    def __init__(self) -> None:
        self.buf = bytearray()

    def write(self, data: bytes) -> None:
        self.buf.extend(data)

    def parse(self) -> tuple[str, dict[str, str], bytes]:
        head, _, body = bytes(self.buf).partition(b"\r\n\r\n")
        lines = head.decode("latin1").split("\r\n")
        status = lines[0]
        hdrs: dict[str, str] = {}
        for line in lines[1:]:
            k, _, v = line.partition(":")
            hdrs[k.strip().lower()] = v.strip()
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

    def test_sitemap_xml_is_valid(self) -> None:
        tree = ET.parse(PUBLIC / "sitemap.xml")
        root = tree.getroot()
        locs = [el.text for el in root.findall(".//{http://www.sitemaps.org/schemas/sitemap/0.9}loc")]
        self.assertIn("https://biggtoss.com/", locs)

    def test_llms_txt_has_core_sections(self) -> None:
        text = (PUBLIC / "llms.txt").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("# Bigg Toss"))
        self.assertIn("https://biggtoss.com/", text)
        self.assertIn("Frequently Asked Questions", text)
        self.assertIn("Salman Khan", text)
        self.assertIn("Teapot Throne", text)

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

    def test_stats_html_is_noindex(self) -> None:
        html = (PUBLIC / "stats.html").read_text(encoding="utf-8")
        self.assertIn('<meta name="robots" content="noindex">', html)


class ServerSeoHeadersTests(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
