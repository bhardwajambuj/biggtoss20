"""Tests for Bigg Toss Kannada (Season 13) & Telugu (Season 10) editions."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "public"
EXPECTED_ROOMS = {"garden", "living", "kitchen", "bed", "bath", "conf", "r20", "r2x"}


class KannadaTeluguWorldAndCastTests(unittest.TestCase):
    def test_kannada_and_telugu_worlds_are_distinct_and_reachable(self) -> None:
        import world
        import world_kannada
        import world_marathi
        import world_telugu

        hw = world.hindi_world
        mw = world_marathi.marathi_world
        kw = world_kannada.kannada_world
        tw = world_telugu.telugu_world

        for name, w in (("kannada", kw), ("telugu", tw)):
            with self.subTest(edition=name):
                self.assertEqual({r["id"] for r in w.ROOMS}, EXPECTED_ROOMS)
                self.assertFalse(w.blocked(*w.SPAWN_GATE))
                self.assertFalse(w.blocked(*w.SPAWN_2X))
                self.assertTrue(w.PERCHES)
                self.assertGreaterEqual(len(w.SEATS), 20)
                self.assertEqual({s["k"] for s in w.SEATS}, {"throne", "pod", "conf", "bed", "sit", "basket"})

                gx, gy = w.SPAWN_GATE
                for room in w.ROOMS:
                    tx, ty = w.random_point(room["id"])
                    self.assertTrue(w.find_path(gx, gy, tx, ty), f"{name}: no path to {room['id']}")

                bx, by = w.BAG
                self.assertTrue(w.find_path(gx, gy, bx + 48, by), f"{name}: no path to bag")
                mini = next(d for d in w.DOORS if d.get("mini"))
                mx, my, mw_w, mw_h = mini["r"]
                self.assertTrue(w.find_path(gx, gy, mx + mw_w / 2, my + mw_h / 2), f"{name}: no path to mini")

        # Layouts must be distinct from Hindi, Marathi, and each other
        self.assertNotEqual(kw.WATER, hw.WATER)
        self.assertNotEqual(kw.WATER, mw.WATER)
        self.assertNotEqual(tw.WATER, kw.WATER)
        self.assertNotEqual({r["id"]: r["r"] for r in kw.ROOMS}, {r["id"]: r["r"] for r in tw.ROOMS})

    def test_kannada_and_telugu_cast_json_structure(self) -> None:
        for filename, host_id, host_name in (
            ("kannada_cast.json", "sudeep", "Kichcha Sudeep"),
            ("telugu_cast.json", "nagarjuna", "Akkineni Nagarjuna"),
        ):
            with self.subTest(file=filename):
                data = json.loads((PUBLIC / "data" / filename).read_text(encoding="utf-8"))
                self.assertEqual(data["host"]["id"], host_id)
                self.assertEqual(data["host"]["name"], host_name)
                self.assertGreaterEqual(len(data["host"]["quips"]), 12)
                self.assertGreaterEqual(len(data["host"]["block"]), 6)
                self.assertGreaterEqual(len(data["generic"]), 8)
                self.assertGreaterEqual(len(data["ouch"]), 6)
                self.assertEqual(len(data["cast"]), 18)
                self.assertEqual(len({c["id"] for c in data["cast"]}), 18)
                self.assertEqual(len({c["short"] for c in data["cast"]}), 18)
                for member in data["cast"]:
                    self.assertGreaterEqual(len(member["quips"]), 3)

    def test_edition_html_entrypoints_and_portal_cards(self) -> None:
        for edition in ("kannada", "telugu"):
            html = (PUBLIC / f"{edition}.html").read_text(encoding="utf-8")
            self.assertIn(f'data-edition="{edition}"', html)
            self.assertIn("/js/main.js?v=editions-12", html)

        index_html = (PUBLIC / "index.html").read_text(encoding="utf-8")
        for edition in ("hindi", "marathi", "kannada", "telugu"):
            self.assertIn(f'data-edition="{edition}"', index_html)


@unittest.skipIf(sys.platform == "win32", "server.py imports Unix fcntl")
class KannadaTeluguServerTests(unittest.TestCase):
    def test_editions_registered_and_isolated(self) -> None:
        import server

        self.assertIn("kannada", server.EDITIONS)
        self.assertIn("telugu", server.EDITIONS)
        self.assertIsNot(server.EDITIONS["kannada"].houses, server.EDITIONS["telugu"].houses)
        self.assertIsNot(server.EDITIONS["kannada"].houses, server.EDITIONS["hindi"].houses)
        self.assertIn("/kannada-ws", server.EDITION_SOCKETS)
        self.assertIn("/telugu-ws", server.EDITION_SOCKETS)
        self.assertIn("/data/kannada_world.json", server._EDITION_WORLD_PATHS)
        self.assertIn("/data/telugu_world.json", server._EDITION_WORLD_PATHS)
