"""Reproduce the /strategy bag-vs-throne numbers against the real scoring code.

Every simulation drives ``server.House`` directly with a fake clock: no
network, no human input and no walking. Each scenario runs in both editions.
"""

from __future__ import annotations

import html as html_lib
import math
import random
import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import server

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "public"
STRATEGY = PUBLIC / "strategy.html"
TIMELINE_SVG = PUBLIC / "guides" / "a3" / "bag-vs-throne-timeline.svg"

T0 = 100.0
CLIENT_SWING_GAP = 0.44
EDITIONS = (server.HINDI_EDITION, server.MARATHI_EDITION)


def _throne_index(world_mod) -> int:
    return next(i for i, s in enumerate(world_mod.SEATS) if s["k"] == "throne")


class _HouseFixture:
    """One isolated house with every contestant parked away from the action."""

    def __init__(self, edition) -> None:
        self.edition = edition
        self.house = server.House("A3TEST", public=False, edition=edition)
        self.world = edition.world
        bx, by = self.world.BAG
        self.bag_spot = (bx + 48, by)
        gx, gy = self.world.SPAWN_GATE
        for e in self.house.ents:
            e.x, e.y = gx, gy
        self.player = self.house.ents[0]
        self.other = self.house.ents[1]

    def stand_at_bag(self, e) -> None:
        e.x, e.y = self.bag_spot

    def park(self, e) -> None:
        e.x, e.y = self.world.SPAWN_GATE

    def punch(self, t: float) -> int:
        before = self.player.trp
        self.house.slap(self.player, t)
        return self.player.trp - before


class SimulationSetupTests(unittest.TestCase):
    def test_fixture_keeps_bag_in_reach_and_contestants_out_of_reach(self) -> None:
        for ed in EDITIONS:
            with self.subTest(edition=ed.id):
                fx = _HouseFixture(ed)
                fx.stand_at_bag(fx.player)
                bx, by = fx.world.BAG
                px, py = fx.player.x, fx.player.y
                self.assertFalse(fx.world.blocked(px, py))
                self.assertLess(math.hypot(bx - px, (by - py) * 1.5), server.BAG_RANGE)
                gx, gy = fx.world.SPAWN_GATE
                self.assertGreater(math.hypot(gx - px, (gy - py) * 1.5), server.SLAP_RANGE)

    def test_both_editions_share_the_scoring_code(self) -> None:
        for ed in EDITIONS:
            house = server.House("A3TEST", public=False, edition=ed)
            self.assertIs(type(house).slap, server.House.slap)
            self.assertIs(type(house).seat_effects, server.House.seat_effects)

    def test_page_timing_constants_match_sources(self) -> None:
        self.assertEqual(server.BAG_COMBO_GAP, 1.5)
        self.assertEqual(server.SLAP_RANGE, 76)
        main_js = (PUBLIC / "js" / "main.js").read_text(encoding="utf-8")
        m = re.search(r"\bSLAP_CD\s*=\s*([0-9.]+)", main_js)
        self.assertIsNotNone(m)
        self.assertEqual(float(m.group(1)), CLIENT_SWING_GAP)
        self.assertLessEqual(server.SLAP_CD, CLIENT_SWING_GAP)


class BagComboSimulationTests(unittest.TestCase):
    def setUp(self) -> None:
        random.seed(20261218)

    def test_ten_continuous_punches_044s_apart(self) -> None:
        for ed in EDITIONS:
            with self.subTest(edition=ed.id):
                fx = _HouseFixture(ed)
                fx.stand_at_bag(fx.player)
                times = [T0 + i * CLIENT_SWING_GAP for i in range(10)]
                gains = [fx.punch(t) for t in times]
                self.assertEqual(gains, [1] * 9 + [6])
                self.assertEqual(sum(gains), 9 * 1 + 6)
                self.assertEqual(sum(gains), 15)
                self.assertEqual(fx.player.bag_n, 10)
                self.assertAlmostEqual(times[-1] - times[0], 3.96, places=9)

    def _nine_then_gap(self, ed, gap: float) -> tuple[_HouseFixture, list[int]]:
        fx = _HouseFixture(ed)
        fx.stand_at_bag(fx.player)
        times = [T0 + i * CLIENT_SWING_GAP for i in range(9)]
        gains = [fx.punch(t) for t in times]
        tenth = times[-1] + gap
        gains.append(fx.punch(tenth))
        return fx, gains

    def test_gap_of_exactly_150s_after_hit_nine_keeps_the_chain(self) -> None:
        for ed in EDITIONS:
            with self.subTest(edition=ed.id):
                ninth = T0 + 8 * CLIENT_SWING_GAP
                self.assertLessEqual((ninth + 1.50) - ninth, server.BAG_COMBO_GAP)
                fx, gains = self._nine_then_gap(ed, 1.50)
                self.assertEqual(gains[-1], 6)
                self.assertEqual(sum(gains), 15)
                self.assertEqual(fx.player.bag_n, 10)

    def test_gap_of_151s_after_hit_nine_resets_the_chain(self) -> None:
        for ed in EDITIONS:
            with self.subTest(edition=ed.id):
                fx, gains = self._nine_then_gap(ed, 1.51)
                self.assertEqual(gains[-1], 1)
                self.assertEqual(sum(gains), 10)
                self.assertEqual(fx.player.bag_n, 1)

    def test_reset_chain_needs_ten_more_hits_for_the_next_bonus(self) -> None:
        for ed in EDITIONS:
            with self.subTest(edition=ed.id):
                fx, _ = self._nine_then_gap(ed, 1.51)
                start = T0 + 8 * CLIENT_SWING_GAP + 1.51
                gains = [fx.punch(start + i * CLIENT_SWING_GAP) for i in range(1, 10)]
                self.assertEqual(gains, [1] * 8 + [6])

    def test_eligible_housemate_in_reach_takes_the_swing_before_the_bag(self) -> None:
        for ed in EDITIONS:
            with self.subTest(edition=ed.id):
                fx = _HouseFixture(ed)
                fx.stand_at_bag(fx.player)
                fx.other.x, fx.other.y = fx.player.x + 30, fx.player.y
                hp = fx.other.hp
                gain = fx.punch(T0)
                self.assertEqual(gain, 10)
                self.assertEqual(fx.player.bag_n, 0)
                self.assertEqual(fx.other.hp, hp - 1)

    def test_airborne_housemate_is_skipped_and_the_bag_is_punched(self) -> None:
        for ed in EDITIONS:
            with self.subTest(edition=ed.id):
                fx = _HouseFixture(ed)
                fx.stand_at_bag(fx.player)
                fx.other.x, fx.other.y = fx.player.x + 30, fx.player.y
                fx.other.air = T0 + 0.45
                hp = fx.other.hp
                self.assertEqual(fx.punch(T0), 1)
                self.assertEqual(fx.player.bag_n, 1)
                self.assertEqual(fx.other.hp, hp)

    def test_slap_between_bag_punches_keeps_chain_if_next_bag_hit_is_within_gap(self) -> None:
        for ed in EDITIONS:
            with self.subTest(edition=ed.id):
                fx = _HouseFixture(ed)
                fx.stand_at_bag(fx.player)
                times = [T0 + i * CLIENT_SWING_GAP for i in range(9)]
                gains = [fx.punch(t) for t in times]
                fx.other.x, fx.other.y = fx.player.x + 30, fx.player.y
                gains.append(fx.punch(times[-1] + 0.44))
                fx.park(fx.other)
                gains.append(fx.punch(times[-1] + 0.88))
                self.assertEqual(gains, [1] * 9 + [10, 6])
                self.assertEqual(sum(gains), 25)

    def test_slapping_for_too_long_resets_the_bag_chain(self) -> None:
        for ed in EDITIONS:
            with self.subTest(edition=ed.id):
                fx = _HouseFixture(ed)
                fx.stand_at_bag(fx.player)
                times = [T0 + i * CLIENT_SWING_GAP for i in range(9)]
                gains = [fx.punch(t) for t in times]
                fx.other.hp = 5
                for k in range(1, 4):
                    fx.other.x, fx.other.y = fx.player.x + 30, fx.player.y
                    gains.append(fx.punch(times[-1] + k * 0.44))
                fx.park(fx.other)
                gains.append(fx.punch(times[-1] + 4 * 0.44))
                self.assertEqual(gains, [1] * 9 + [10, 10, 10, 1])
                self.assertEqual(fx.player.bag_n, 1)


class ThroneSimulationTests(unittest.TestCase):
    def setUp(self) -> None:
        random.seed(20261218)

    def _seat(self, fx: _HouseFixture, t: float) -> int:
        si = _throne_index(fx.world)
        self.assertTrue(fx.house.sit(fx.player, si, t))
        return si

    def test_five_credited_seconds_from_a_fresh_accumulator_pay_15(self) -> None:
        for ed in EDITIONS:
            with self.subTest(edition=ed.id):
                fx = _HouseFixture(ed)
                self.assertEqual(fx.player.acc, 0.0)
                self._seat(fx, T0)
                credits = []
                for step in range(1, 21):
                    before = fx.player.trp
                    fx.house.seat_effects(fx.player, T0 + step * 0.25, 0.25)
                    if fx.player.trp != before:
                        credits.append((step * 0.25, fx.player.trp - before))
                self.assertEqual(credits, [(1.0, 3), (2.0, 3), (3.0, 3), (4.0, 3), (5.0, 3)])
                self.assertEqual(fx.player.trp, 5 * 3)

    def test_partial_second_carries_over_after_standing_up(self) -> None:
        for ed in EDITIONS:
            with self.subTest(edition=ed.id):
                fx = _HouseFixture(ed)
                si = self._seat(fx, T0)
                for step in range(1, 4):
                    fx.house.seat_effects(fx.player, T0 + step * 0.25, 0.25)
                self.assertEqual(fx.player.trp, 0)
                fx.house.unseat(fx.player)
                self.assertTrue(fx.house.sit(fx.player, si, T0 + 2))
                fx.house.seat_effects(fx.player, T0 + 2.25, 0.25)
                self.assertEqual(fx.player.trp, 3)

    def test_seated_player_cannot_swing(self) -> None:
        for ed in EDITIONS:
            with self.subTest(edition=ed.id):
                fx = _HouseFixture(ed)
                self._seat(fx, T0)
                fx.other.x, fx.other.y = fx.player.x + 30, fx.player.y
                hp = fx.other.hp
                fx.house.slap(fx.player, T0 + 1)
                self.assertEqual(fx.player.trp, 0)
                self.assertEqual(fx.other.hp, hp)

    def test_one_slap_unseats_and_stuns_the_throne_holder(self) -> None:
        for ed in EDITIONS:
            with self.subTest(edition=ed.id):
                fx = _HouseFixture(ed)
                self._seat(fx, T0)
                fx.other.x, fx.other.y = fx.player.x + 30, fx.player.y
                hp = fx.player.hp
                fx.house.slap(fx.other, T0 + 1)
                self.assertEqual(fx.other.trp, 10)
                self.assertEqual(fx.player.seat, -1)
                self.assertEqual(fx.house.seats, {})
                self.assertEqual(fx.player.hp, hp - 1)
                self.assertAlmostEqual(fx.player.stun, T0 + 1 + 0.8)


class ThroneToBagDistanceTests(unittest.TestCase):
    """Calculated walking estimates quoted on /strategy (not timed play)."""

    WALK_SPEED = 215

    def test_main_js_walk_speed(self) -> None:
        main_js = (PUBLIC / "js" / "main.js").read_text(encoding="utf-8")
        m = re.search(r"\bSPEED\s*=\s*([0-9.]+)", main_js)
        self.assertIsNotNone(m)
        self.assertEqual(float(m.group(1)), self.WALK_SPEED)

    def test_bag_is_south_west_in_hindi_and_south_east_in_marathi(self) -> None:
        hw, mw = server.HINDI_EDITION.world, server.MARATHI_EDITION.world
        h_seat, m_seat = hw.SEATS[_throne_index(hw)], mw.SEATS[_throne_index(mw)]
        self.assertLess(hw.BAG[0], h_seat["x"])
        self.assertGreater(hw.BAG[1], h_seat["y"])
        self.assertGreater(mw.BAG[0], m_seat["x"])
        self.assertGreater(mw.BAG[1], m_seat["y"])

    def test_throne_to_bag_walk_is_several_seconds(self) -> None:
        expected = {"hindi": (3.2, 6.3), "marathi": (3.8, 6.8)}
        for ed in EDITIONS:
            with self.subTest(edition=ed.id):
                w = ed.world
                s = w.SEATS[_throne_index(w)]
                start = (s["ex"], s["ey"])
                goal = (w.BAG[0] + 48, w.BAG[1])
                straight = math.dist(start, goal) / self.WALK_SPEED
                path = w.find_path(*start, *goal)
                self.assertTrue(path)
                pts = [start] + [tuple(p) for p in path]
                routed = sum(math.dist(a, b) for a, b in zip(pts, pts[1:])) / self.WALK_SPEED
                lo, nav = expected[ed.id]
                self.assertAlmostEqual(straight, lo, delta=0.05)
                self.assertAlmostEqual(routed, nav, delta=0.05)


class StrategyPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.raw = STRATEGY.read_text(encoding="utf-8")
        body = re.search(r"<main\b.*?</main>", cls.raw, re.S)
        assert body is not None
        cls.main = body.group(0)
        text = re.sub(r"<[^>]+>", " ", cls.main)
        cls.text = re.sub(r"\s+", " ", html_lib.unescape(text))

    def test_leads_with_the_decision_question(self) -> None:
        m = re.search(r'id="bag-vs-throne".*?<h2[^>]*>(.*?)</h2>', self.main, re.S)
        self.assertIsNotNone(m)
        self.assertIn("When should I leave the throne for the bag?", html_lib.unescape(m.group(1)))
        first_h2 = re.search(r"<h2[^>]*>(.*?)</h2>", self.main, re.S)
        self.assertEqual(first_h2.group(1), m.group(1))

    def test_states_the_reproducible_comparison(self) -> None:
        for phrase in (
            "9 × 1 + 6 = 15",
            "5 × 3 = 15",
            "3.96 s",
            "1.50 s",
            "1.51 s",
            "10 TRP",
        ):
            self.assertIn(phrase, self.text, phrase)

    def test_separates_simulation_calculation_and_human_play(self) -> None:
        for label in ("Calculated", "Simulated", "fake clock", "not a human playtest"):
            self.assertIn(label, self.text, label)

    def test_links_to_rules_maps_and_both_editions(self) -> None:
        for href in (
            "/how-to-play#scoring",
            "/how-to-play#controls",
            "/rooms#hindi",
            "/rooms#marathi",
            "/hindi",
            "/marathi",
        ):
            self.assertIn(f'href="{href}"', self.main, href)

    def test_has_a_mobile_tactic_without_the_minimap(self) -> None:
        self.assertIn('id="mobile"', self.main)
        self.assertIn("minimap", self.text)
        self.assertIn("Punch the bag (+TRP)", self.text)

    def test_avoids_unsupported_or_celebrity_claims(self) -> None:
        for banned in ("Mary Kom", "Salman", "Riteish", "Pro Rhythm", "best strategy", "#1"):
            self.assertNotIn(banned, self.text, banned)

    def test_timeline_figure_is_local_and_described(self) -> None:
        m = re.search(r'<img[^>]*src="/guides/a3/bag-vs-throne-timeline\.svg\?v=[\w.-]+"[^>]*>', self.main)
        self.assertIsNotNone(m, "timeline image missing or unversioned")
        self.assertRegex(m.group(0), r'alt="[^"]{40,}"')
        root = ET.parse(TIMELINE_SVG).getroot()
        self.assertTrue(root.tag.endswith("svg"))
        ns = {"s": "http://www.w3.org/2000/svg"}
        self.assertIsNotNone(root.find("s:title", ns))
        svg_text = TIMELINE_SVG.read_text(encoding="utf-8")
        for token in ("3.96 s", "5.00 s", "5.03 s", "Simulated"):
            self.assertIn(token, svg_text, token)

    def test_keeps_shared_chrome_and_ad_tags_untouched(self) -> None:
        self.assertIn('<nav class="site-nav" aria-label="Primary navigation">', self.raw)
        self.assertIn('<footer class="site-footer">', self.raw)
        self.assertIn('<meta name="google-adsense-account" content="ca-pub-6778354004276731">', self.raw)
        self.assertEqual(self.raw.count("adsbygoogle.js"), 1)


if __name__ == "__main__":
    unittest.main()
