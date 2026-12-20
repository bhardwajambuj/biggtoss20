"""Checks that /housemates matches both cast files and the game behaviour it describes."""

from __future__ import annotations

import html as html_lib
import json
import math
import re
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "public"
PAGE = PUBLIC / "housemates.html"

EDITIONS = {
    "hindi": {"cast_file": "cast.json", "play": "/hindi", "other_play": "/marathi"},
    "marathi": {"cast_file": "marathi_cast.json", "play": "/marathi", "other_play": "/hindi"},
}

# Fields a cast entry may carry. None of them is a gameplay stat; anything new must be
# reviewed against the "same for every housemate" claims on the page.
PRESENTATION_FIELDS = {
    "id", "name", "short", "tag", "skin", "h", "w", "fem", "neck", "hair", "beard", "beardc",
    "face", "outfit", "acc", "quips", "punch",
}

CARD_RE = re.compile(
    r'<article class="cast-card( wild)?" id="(?P<anchor>[a-z]+-[a-z]+)" data-cast-id="(?P<cid>[a-z]+)">'
    r"(?P<body>.*?)</article>",
    re.S,
)


def _load_cast(edition: str) -> dict:
    return json.loads((PUBLIC / "data" / EDITIONS[edition]["cast_file"]).read_text(encoding="utf-8"))


def _text(fragment: str) -> str:
    return html_lib.unescape(re.sub(r"<[^>]+>", "", fragment)).strip()


def _section(page: str, sid: str) -> str:
    m = re.search(rf'<section[^>]*\bid="{sid}"[^>]*>(.*?)</section>', page, re.S)
    if m is None:
        raise AssertionError(f"missing section #{sid}")
    return m.group(1)


def _cards(section: str) -> list[dict]:
    cards = []
    for m in CARD_RE.finditer(section):
        body = m.group("body")
        h3 = re.search(r"<h3>(.*?)</h3>", body, re.S)
        label = re.search(r"label in game: <b>(.*?)</b>", body, re.S)
        cards.append({
            "wild": bool(m.group(1)),
            "anchor": m.group("anchor"),
            "id": m.group("cid"),
            "name": _text(h3.group(1)) if h3 else None,
            "label": _text(label.group(1)) if label else None,
            "quips": [_text(q) for q in re.findall(r'<li data-field="quip">(.*?)</li>', body, re.S)],
            "badge": 'class="badge wild"' in body,
        })
    return cards


def _jsonld(page: str) -> list[dict]:
    blocks = re.findall(r'<script\s+type="application/ld\+json">\s*(.*?)\s*</script>', page, re.S)
    graph = []
    for block in blocks:
        data = json.loads(block)
        graph.extend(data.get("@graph", [data]))
    return graph


class HousematesPageMatchesCastFilesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.page = PAGE.read_text(encoding="utf-8")

    def test_each_edition_lists_exactly_its_playable_ids_in_picker_order(self) -> None:
        for edition in EDITIONS:
            cast = _load_cast(edition)["cast"]
            cards = _cards(_section(self.page, edition))
            self.assertEqual([c["id"] for c in cards], [c["id"] for c in cast], edition)
            self.assertEqual([c["anchor"] for c in cards], [f"{edition}-{c['id']}" for c in cast], edition)

    def test_names_labels_and_lines_match_cast_files(self) -> None:
        for edition in EDITIONS:
            cast = {c["id"]: c for c in _load_cast(edition)["cast"]}
            for card in _cards(_section(self.page, edition)):
                src = cast[card["id"]]
                self.assertEqual(card["name"], src["name"], card["anchor"])
                self.assertEqual(card["label"], src["short"], card["anchor"])
                self.assertEqual(card["quips"], src["quips"], card["anchor"])

    def test_unverified_card_tags_are_not_republished(self) -> None:
        text = html_lib.unescape(self.page)
        for edition in EDITIONS:
            data = _load_cast(edition)
            for c in data["cast"] + [data["host"]]:
                self.assertNotIn(c["tag"], text, f"{edition}:{c['id']}")
        self.assertNotIn('data-field="tag"', self.page)
        self.assertNotIn("Card text", self.page)

    def test_third_line_count_matches_marathi_copy(self) -> None:
        three = sum(1 for c in _load_cast("marathi")["cast"] if len(c["quips"]) >= 3)
        self.assertEqual(three, 13)
        self.assertIn("Thirteen Marathi characters have a third line", self.page)
        self.assertTrue(all(len(c["quips"]) == 2 for c in _load_cast("hindi")["cast"]))

    def test_wildcard_marks_follow_the_picker_rule(self) -> None:
        # main.js marks picker cards with index >= 16 as WILDCARD.
        main_js = (PUBLIC / "js" / "main.js").read_text(encoding="utf-8")
        self.assertIn("(i >= 16 ? ' wild' : '')", main_js)
        for edition in EDITIONS:
            cast = _load_cast(edition)["cast"]
            cards = _cards(_section(self.page, edition))
            for i, (card, src) in enumerate(zip(cards, cast)):
                expected = i >= 16
                self.assertEqual(card["wild"], expected, card["anchor"])
                self.assertEqual(card["badge"], expected, card["anchor"])
                self.assertEqual(src["tag"].startswith("Wildcard"), expected, card["anchor"])

    def test_hosts_are_never_presented_as_playable(self) -> None:
        all_cards = [c for e in EDITIONS for c in _cards(_section(self.page, e))]
        card_ids = {c["id"] for c in all_cards}
        card_names = {c["name"] for c in all_cards}
        hosts = _section(self.page, "hosts")
        for edition in EDITIONS:
            data = _load_cast(edition)
            host = data["host"]
            self.assertTrue(host.get("host"))
            self.assertNotIn(host["id"], [c["id"] for c in data["cast"]])
            self.assertNotIn(host["id"], card_ids)
            self.assertNotIn(host["name"], card_names)
            self.assertNotIn(f'id="{edition}-{host["id"]}"', self.page)
            self.assertIn(f"<h3>{host['name']}</h3>", hosts)
        self.assertNotIn("data-cast-id", hosts)

    def test_anchors_are_unique_and_in_page_links_resolve(self) -> None:
        ids = re.findall(r'\bid="([^"]+)"', self.page)
        self.assertEqual(len(ids), len(set(ids)), "duplicate id attributes")
        for required in ("hindi", "marathi", "what-changes", "switching", "taken", "hosts"):
            self.assertIn(required, ids)
        for target in re.findall(r'href="#([^"]+)"', self.page):
            self.assertIn(target, ids, f"broken in-page link #{target}")

    def test_edition_sections_link_back_to_their_own_house_only(self) -> None:
        for edition, cfg in EDITIONS.items():
            hrefs = re.findall(r'href="([^"]+)"', _section(self.page, edition))
            self.assertIn(cfg["play"], hrefs, edition)
            self.assertIn(f"/rooms#{edition}", hrefs, edition)
            other = "marathi" if edition == "hindi" else "hindi"
            for href in hrefs:
                self.assertNotEqual(href, cfg["other_play"], edition)
                self.assertFalse(href.endswith(f"#{other}"), f"{edition} links to {href}")
                self.assertNotIn("?h=", href, edition)

    def test_structured_data_lists_match_cast_files_and_exclude_hosts(self) -> None:
        lists = {n["@id"]: n for n in _jsonld(self.page) if n.get("@type") == "ItemList"}
        self.assertEqual(len(lists), 2)
        for edition in EDITIONS:
            data = _load_cast(edition)
            item_list = lists[f"https://biggtoss.com/housemates#{edition}-list"]
            items = item_list["itemListElement"]
            self.assertEqual(item_list["numberOfItems"], len(data["cast"]))
            self.assertEqual([i["name"] for i in items], [c["name"] for c in data["cast"]])
            self.assertEqual([i["position"] for i in items], list(range(1, len(data["cast"]) + 1)))
            self.assertEqual(
                [i["url"] for i in items],
                [f"https://biggtoss.com/housemates#{edition}-{c['id']}" for c in data["cast"]],
            )
            self.assertNotIn(data["host"]["name"], [i["name"] for i in items])

    def test_page_is_static_text_without_media_or_extra_scripts(self) -> None:
        # The site-wide navigation owns its decorative icon; the guide remains text-only.
        content = re.sub(r'<nav class="site-nav".*?</nav>', "", self.page, count=1, flags=re.S)
        for tag in ("img", "picture", "video", "audio", "canvas", "iframe", "svg", "object", "embed"):
            self.assertNotRegex(content, rf"<{tag}\b", tag)
        scripts = re.findall(r"<script\b([^>]*)>", self.page)
        for attrs in scripts:
            self.assertTrue(
                'type="application/ld+json"' in attrs
                or "pagead2.googlesyndication.com" in attrs
                or re.fullmatch(r' defer src="/js/nav-menu\.js\?v=\d+"', attrs) is not None,
                f"unexpected script: {attrs}",
            )
        self.assertNotIn("Playstyle", self.page)
        self.assertNotRegex(self.page, r"@keyframes|animation:")

    def test_cast_entries_carry_no_gameplay_stats(self) -> None:
        for edition in EDITIONS:
            data = _load_cast(edition)
            for c in data["cast"]:
                self.assertLessEqual(set(c), PRESENTATION_FIELDS, f"{edition}:{c['id']}")
            punchers = sorted(c["id"] for c in data["cast"] if c.get("punch"))
            self.assertEqual(punchers, ["mary"] if edition == "hindi" else ["ruchita"])

    def test_punch_flag_only_changes_hit_effects(self) -> None:
        main_js = (PUBLIC / "js" / "main.js").read_text(encoding="utf-8")
        uses = [line for line in main_js.splitlines() if "L.punch" in line]
        self.assertTrue(uses)
        for line in uses:
            self.assertTrue("PUNCH_WORDS" in line or "sfx.punch" in line, line)
        self.assertIn("const PUNCH_WORDS = ['PUNCH!', 'KNOCKOUT!', 'DHISHOOM!'];", main_js)
        server_src = (ROOT / "server.py").read_text(encoding="utf-8")
        self.assertNotRegex(server_src, r'\[\s*"punch"\s*\]|get\(\s*"punch"')

    def test_speaking_keys_match_page_copy(self) -> None:
        main_js = (PUBLIC / "js" / "main.js").read_text(encoding="utf-8")
        self.assertIn("const q = k < own.length ? 500 + k : own.length + ((Math.random() * data.generic.length) | 0);", main_js)
        self.assertIn("/^Digit[1-4]$/.test(ev.code)", main_js)
        self.assertIn("bind('#tSay', () => doSay((Math.random() * 3) | 0));", main_js)


class _Transport:
    def get_write_buffer_size(self) -> int:
        return 0


class _Writer:
    def __init__(self) -> None:
        self.transport = _Transport()
        self.sent: list[bytes] = []

    def write(self, data: bytes) -> None:
        self.sent.append(data)

    def close(self) -> None:
        pass

    def messages(self) -> list[dict]:
        out = []
        for frame in self.sent:
            n = frame[1] & 0x7F
            start = 4 if n == 126 else 10 if n == 127 else 2
            out.append(json.loads(frame[start:].decode()))
        return out


class HousemateBehaviourSimulationTests(unittest.TestCase):
    """Isolated, in-memory simulation of the server; nothing is logged or persisted."""

    def setUp(self) -> None:
        import server

        self.server = server
        self.clock = 1000.0
        for ed in server.EDITIONS.values():
            saved = dict(ed.houses)
            ed.houses.clear()
            self.addCleanup(self._restore_houses, ed.houses, saved)
            for name in ("start", "switch", "end"):
                patcher = mock.patch.object(ed.playlog, name, return_value=None)
                patcher.start()
                self.addCleanup(patcher.stop)
        saved_clients = set(server.CLIENTS)
        self.addCleanup(self._restore_clients, saved_clients)
        for target, kwargs in (("now", {"side_effect": lambda: self.clock}), ("_game_ready", {"return_value": True})):
            patcher = mock.patch.object(server, target, **kwargs)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _restore_houses(self, houses: dict, saved: dict) -> None:
        houses.clear()
        houses.update(saved)

    def _restore_clients(self, saved: set) -> None:
        self.server.CLIENTS.clear()
        self.server.CLIENTS.update(saved)

    def _join(self, ed, cid: str, house: str | None = None):
        client = self.server.Client(None, _Writer(), edition=ed)
        msg = {"t": "join", "c": cid}
        if house:
            msg["house"] = house
        client.join(msg)
        return client

    def _last(self, client, kind: str) -> dict | None:
        found = [m for m in client.w.messages() if m.get("t") == kind]
        return found[-1] if found else None

    def test_switch_keeps_trp_lives_hp_position_and_hands_old_body_to_bots(self) -> None:
        for ed in self.server.EDITIONS.values():
            with self.subTest(edition=ed.id):
                p = self._join(ed, ed.cast_ids[0], "GUIDE" + ed.id[0].upper())
                old = p.ent
                old.trp, old.lives, old.hp, old.slaps = 137, 1, 3, 9
                old.x, old.y, old.f = 412.0, 377.0, -1
                target = p.house.ents[ed.cast_ids.index(ed.cast_ids[4])]
                target.trp, target.lives, target.hp = 0, 2, self.server.MAXHP

                p.switch({"c": ed.cast_ids[4]})

                self.assertIs(p.ent, target)
                self.assertEqual((p.ent.trp, p.ent.lives, p.ent.hp, p.ent.slaps), (137, 1, 3, 9))
                self.assertEqual((p.ent.x, p.ent.y, p.ent.f), (412.0, 377.0, -1))
                self.assertIs(p.ent.client, p)
                self.assertIsNone(old.client)
                self.assertEqual((old.trp, old.lives, old.hp), (0, 2, self.server.MAXHP))
                self.assertIsNone(self._last(p, "noswitch"))

    def test_switch_drops_seat_and_leaves_bag_combo_behind(self) -> None:
        for ed in self.server.EDITIONS.values():
            with self.subTest(edition=ed.id):
                p = self._join(ed, ed.cast_ids[1], "SEAT" + ed.id[0].upper())
                throne = next(i for i, s in enumerate(ed.world.SEATS) if s["k"] == "throne")
                self.assertTrue(p.house.sit(p.ent, throne, self.clock))
                old = p.ent
                old.bag_n, old.bag_t = 9, self.clock

                p.switch({"c": ed.cast_ids[2]})

                self.assertEqual(p.ent.seat, -1)
                self.assertNotIn(throne, p.house.seats)
                self.assertEqual(p.ent.bag_n, 0)
                self.assertEqual(old.bag_n, 9)

    def test_switch_refused_when_taken_knocked_out_or_too_soon(self) -> None:
        for ed in self.server.EDITIONS.values():
            with self.subTest(edition=ed.id):
                code = "RULE" + ed.id[0].upper()
                a = self._join(ed, ed.cast_ids[0], code)
                b = self._join(ed, ed.cast_ids[1], code)
                self.assertIs(a.house, b.house)

                b.switch({"c": ed.cast_ids[0]})
                self.assertEqual(self._last(b, "noswitch"), {"t": "noswitch", "why": "taken"})

                b.ent.ko_until = self.clock + 1
                b.switch({"c": ed.cast_ids[2]})
                self.assertEqual(self._last(b, "noswitch")["why"], "ko")
                b.ent.ko_until = 0.0

                b.switch({"c": ed.cast_ids[2]})
                self.assertIs(b.ent, b.house.ents[2])
                self.clock += self.server.SWITCH_CD - 0.5
                b.switch({"c": ed.cast_ids[3]})
                self.assertEqual(self._last(b, "noswitch")["why"], "wait")
                self.assertIs(b.ent, b.house.ents[2])
                self.clock += 1.0
                b.switch({"c": ed.cast_ids[3]})
                self.assertIs(b.ent, b.house.ents[3])
                self.assertEqual(self.server.SWITCH_CD, 4.0)

    def test_taken_housemate_in_private_and_public_houses(self) -> None:
        for ed in self.server.EDITIONS.values():
            with self.subTest(edition=ed.id):
                code = "PRIV" + ed.id[0].upper()
                first = self._join(ed, ed.cast_ids[5], code)
                second = self._join(ed, ed.cast_ids[5], code)
                self.assertIsNone(second.ent)
                taken = self._last(second, "taken")
                self.assertIsNotNone(taken)
                self.assertIn(str(first.ent.i), taken["taken"])

                pub1 = self._join(ed, ed.cast_ids[6])
                pub2 = self._join(ed, ed.cast_ids[6])
                self.assertTrue(pub1.house.public and pub2.house.public)
                self.assertIsNot(pub1.house, pub2.house)
                pub3 = self._join(ed, ed.cast_ids[7])
                self.assertIn(pub3.house, (pub1.house, pub2.house))

    def test_editions_keep_separate_houses(self) -> None:
        hindi, marathi = self.server.HINDI_EDITION, self.server.MARATHI_EDITION
        self.assertIsNot(hindi.houses, marathi.houses)
        h = self._join(hindi, hindi.cast_ids[0], "SAME1")
        m = self._join(marathi, marathi.cast_ids[0], "SAME1")
        self.assertIsNotNone(m.ent)
        self.assertIsNot(h.house, m.house)

    def test_every_housemate_starts_equal_with_the_same_reach_and_slap_reward(self) -> None:
        reach = self.server.SLAP_RANGE
        for ed in self.server.EDITIONS.values():
            house = self.server.House("REACH", public=False, edition=ed)
            bx, by = ed.world.BAG
            house.host.x, house.host.y = bx + 4000, by + 4000
            for e in house.ents:
                self.assertEqual((e.hp, e.lives, e.trp), (self.server.MAXHP, 2, 0), ed.cast_ids[e.i])
            for i, attacker in enumerate(house.ents):
                victim = house.ents[(i + 1) % len(house.ents)]
                for e in house.ents:
                    e.x, e.y, e.ko_until, e.air, e.seat = bx + 3000 + 50 * e.i, by + 3000, 0.0, 0.0, -1
                for gap, should_hit in ((reach - 1, True), (reach + 1, False)):
                    with self.subTest(edition=ed.id, attacker=ed.cast_ids[i], gap=gap):
                        attacker.x, attacker.y = bx + 2000.0, by + 2000.0
                        victim.x, victim.y = attacker.x + gap, attacker.y
                        victim.hp, victim.lives = self.server.MAXHP, 2
                        attacker.trp, attacker.next_slap, attacker.stun = 0, 0.0, 0.0
                        house.slap(attacker, self.clock)
                        self.assertEqual(attacker.trp, 10 if should_hit else 0)
                        self.assertEqual(victim.hp, self.server.MAXHP - 1 if should_hit else self.server.MAXHP)

    def test_host_is_not_playable_and_cannot_be_hit(self) -> None:
        for ed in self.server.EDITIONS.values():
            with self.subTest(edition=ed.id):
                self.assertEqual(ed.host_i, len(ed.cast_ids))
                self.assertNotIn(ed.host_char["id"], ed.cast_ids)
                self.assertEqual(len(ed.host_char["block"]), 6)
                p = self._join(ed, ed.cast_ids[0], "HOST" + ed.id[0].upper())
                house = p.house
                self.assertNotIn(house.host, house.ents)
                bx, by = ed.world.BAG
                for e in house.ents:
                    e.x, e.y = bx + 3000 + 50 * e.i, by + 3000
                p.ent.x, p.ent.y = bx + 2000.0, by + 2000.0
                house.host.x, house.host.y = p.ent.x + 10, p.ent.y
                host_hp, before = house.host.hp, p.ent.trp
                p.w.sent.clear()
                house.slap(p.ent, self.clock)
                self.assertEqual(house.host.hp, host_hp)
                self.assertEqual(p.ent.trp, before)
                slaps = [m for m in p.w.messages() if m.get("t") == "slap"]
                self.assertEqual(slaps[-1].get("h"), 1)
                self.assertEqual(slaps[-1].get("v"), -1)
                self.assertLess(self.server.HOST_SPEED, self.server.BOT_SPEED)


if __name__ == "__main__":
    unittest.main()
