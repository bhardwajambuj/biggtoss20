"""Tests for Bigg Toss Marathi Season 6 edition, routing, world, and DB isolation."""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "public"


class _DummyWriter:
    def __init__(self) -> None:
        self.buf = bytearray()
        self.closed = False

    def write(self, data: bytes) -> None:
        self.buf.extend(data)

    async def drain(self) -> None:
        return None

    def close(self) -> None:
        self.closed = True

    def parse(self) -> tuple[str, dict[str, str], bytes]:
        head, _, body = bytes(self.buf).partition(b"\r\n\r\n")
        lines = head.decode("latin1").split("\r\n")
        status = lines[0]
        hdrs: dict[str, str] = {}
        for line in lines[1:]:
            if not line:
                continue
            k, _, v = line.partition(":")
            hdrs[k.strip().lower()] = v.strip()
        return status, hdrs, body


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


class MarathiWorldAndCastTests(unittest.TestCase):
    def test_marathi_world_navigation_across_all_rooms(self) -> None:
        import world
        import world_marathi

        mw = world_marathi.marathi_world
        hw = world.hindi_world
        self.assertEqual(len(mw.ROOMS), 8)
        self.assertFalse(mw.blocked(*mw.SPAWN_GATE))
        self.assertFalse(mw.blocked(*mw.SPAWN_2X))
        self.assertTrue(mw.PERCHES)
        self.assertGreaterEqual(len(mw.SEATS), 20)

        # Marathi Season 6 layout must be genuinely distinct from Hindi Season 20
        hi_rooms = {r["id"]: r["r"] for r in hw.ROOMS}
        mr_rooms = {r["id"]: r["r"] for r in mw.ROOMS}
        for rid in ("kitchen", "living", "bed", "bath", "r2x", "r20"):
            self.assertNotEqual(mr_rooms[rid], hi_rooms[rid], f"Room {rid} matches Hindi layout")
        self.assertNotEqual(mw.WATER, hw.WATER)
        self.assertNotEqual(mw.SPAWN_GATE, hw.SPAWN_GATE)

        # All 6 gameplay seat kinds and Season 6 props must be present
        seat_kinds = {s["k"] for s in mw.SEATS}
        self.assertEqual(seat_kinds, {"throne", "pod", "conf", "bed", "sit", "basket"})
        prop_kinds = {p["k"] for p in mw.PROPS}
        for k in ("store", "ulta", "telephone", "key_fountain", "lounger", "gym", "keystatue"):
            self.assertIn(k, prop_kinds)
        self.assertNotIn("chimps", prop_kinds)

        gx, gy = mw.SPAWN_GATE
        for room in mw.ROOMS:
            tx, ty = mw.random_point(room["id"])
            path = mw.find_path(gx, gy, tx, ty)
            self.assertTrue(path, f"No path from gate to room {room['id']}")

        # Punching bag & mini shortcut door must also be reachable from SPAWN_GATE
        bx, by = mw.BAG
        self.assertTrue(mw.find_path(gx, gy, bx + 48, by), "No path from gate to punching bag")
        mini = next(d for d in mw.DOORS if d.get("mini"))
        mx, my, mw_w, mw_h = mini["r"]
        self.assertTrue(mw.find_path(gx, gy, mx + mw_w / 2, my + mw_h / 2), "No path to mini door")

    def test_hindi_world_intact(self) -> None:
        import world

        hw = world.hindi_world
        self.assertEqual(len(hw.ROOMS), 8)
        self.assertEqual(len(hw.SEATS), 66)
        self.assertEqual(len(hw.PROPS), 56)
        gx, gy = hw.SPAWN_GATE
        for room in hw.ROOMS:
            tx, ty = hw.random_point(room["id"])
            self.assertTrue(hw.find_path(gx, gy, tx, ty), f"Hindi broken path to {room['id']}")

    def test_marathi_cast_json_structure(self) -> None:
        data = json.loads((PUBLIC / "data" / "marathi_cast.json").read_text(encoding="utf-8"))
        self.assertEqual(data["host"]["id"], "riteish")
        self.assertEqual(data["host"]["name"], "Riteish Deshmukh")
        self.assertTrue(data["host"]["host"])
        self.assertEqual(data["host"]["outfit"]["k"], "bandhgala")
        self.assertEqual(data["host"]["hair"]["front"], "pomp")
        self.assertEqual(data["host"]["beard"], "designer")
        self.assertGreaterEqual(len(data["host"]["quips"]), 10)
        self.assertGreaterEqual(len(data["host"]["block"]), 4)
        self.assertEqual(len(data["cast"]), 18)
        ids = [c["id"] for c in data["cast"]]
        shorts = [c["short"] for c in data["cast"]]
        self.assertEqual(len(set(ids)), 18)
        self.assertEqual(len(set(shorts)), 18)
        outfit_kinds = {c["outfit"]["k"] for c in data["cast"]}
        self.assertTrue({"nauvari", "lehenga", "gown"}.issubset(outfit_kinds))
        for c in data["cast"]:
            self.assertGreaterEqual(len(c["quips"]), 2)
            self.assertIn("outfit", c)
            self.assertIn("hair", c)


class MarathiRoutingAndPortalTests(unittest.TestCase):
    def test_portal_and_edition_pages(self) -> None:
        import server

        w_root = _DummyWriter()
        server.serve_static(w_root, "GET", "/", {})
        st_root, _, body_root = w_root.parse()
        self.assertEqual(st_root, "HTTP/1.1 200 OK")
        self.assertIn(b'href="/hindi"', body_root)
        self.assertIn(b'href="/marathi"', body_root)

        w_hi = _DummyWriter()
        server.serve_static(w_hi, "GET", "/hindi", {})
        st_hi, _, body_hi = w_hi.parse()
        self.assertEqual(st_hi, "HTTP/1.1 200 OK")
        self.assertIn(b'data-edition="hindi"', body_hi)
        self.assertIn(b"Salman Khan", body_hi)

        w_mr = _DummyWriter()
        server.serve_static(w_mr, "GET", "/marathi", {})
        st_mr, _, body_mr = w_mr.parse()
        self.assertEqual(st_mr, "HTTP/1.1 200 OK")
        self.assertIn(b'data-edition="marathi"', body_mr)
        self.assertIn(b"Riteish Deshmukh", body_mr)

        w_world = _DummyWriter()
        server.serve_static(w_world, "GET", "/data/marathi_world.json", {})
        st_w, hdr_w, body_w = w_world.parse()
        self.assertEqual(st_w, "HTTP/1.1 200 OK")
        self.assertEqual(hdr_w.get("cache-control"), "public, max-age=3600")
        parsed_w = json.loads(body_w.decode("utf-8"))
        self.assertEqual(len(parsed_w["rooms"]), 8)

        w_mstats = _DummyWriter()
        server.serve_static(w_mstats, "GET", "/marathi-stats", {})
        st_ms, hdr_ms, _ = w_mstats.parse()
        self.assertEqual(st_ms, "HTTP/1.1 200 OK")
        self.assertEqual(hdr_ms.get("x-robots-tag"), "noindex, nofollow")


class MarathiIsolationAndDatabaseTests(unittest.TestCase):
    def setUp(self) -> None:
        import playlog
        import server

        self.playlog = playlog
        self.server = server
        self._tmpdir = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmpdir.name)

        self._old_houses = dict(server.HOUSES)
        self._old_mr_houses = dict(server.MARATHI_HOUSES)
        self._old_clients = set(server.CLIENTS)
        self._old_log = server.ACCESS_LOG
        self._old_stats_db = server.STATS_DB
        self._old_mr_stats_db = server.MARATHI_STATS_DB
        self._old_game_db = server.GAME_STATS_DB
        self._old_launches = server._launch_times
        self._old_cache = dict(server._stats_cache)
        self._old_mr_cache = dict(server._marathi_stats_cache)
        self._old_all_cache = dict(server._ALL_STATS_SCOPE.stats_cache)
        self._old_hi_sessions = list(playlog.SESSIONS)
        self._old_hi_active = dict(playlog.ACTIVE)

        server.HOUSES.clear()
        server.MARATHI_HOUSES.clear()
        server.CLIENTS.clear()
        server._stats_cache.clear()
        server._marathi_stats_cache.clear()
        server._ALL_STATS_SCOPE.stats_cache.clear()
        playlog.SESSIONS = []
        playlog.ACTIVE = {}
        playlog.marathi_playlog.reset_for_tests()
        self.addCleanup(self._restore)

    def _restore(self) -> None:
        self.server._close_stats_store()
        self.playlog.marathi_playlog.reset_for_tests()
        self.server.HOUSES.clear()
        self.server.HOUSES.update(self._old_houses)
        self.server.MARATHI_HOUSES.clear()
        self.server.MARATHI_HOUSES.update(self._old_mr_houses)
        self.server.CLIENTS.clear()
        self.server.CLIENTS.update(self._old_clients)
        self.server.ACCESS_LOG = self._old_log
        self.server.STATS_DB = self._old_stats_db
        self.server.MARATHI_STATS_DB = self._old_mr_stats_db
        self.server.GAME_STATS_DB = self._old_game_db
        self.server._launch_times = self._old_launches
        self.server._stats_cache.clear()
        self.server._stats_cache.update(self._old_cache)
        self.server._marathi_stats_cache.clear()
        self.server._marathi_stats_cache.update(self._old_mr_cache)
        self.server._ALL_STATS_SCOPE.stats_cache.clear()
        self.server._ALL_STATS_SCOPE.stats_cache.update(self._old_all_cache)
        self.playlog.SESSIONS = self._old_hi_sessions
        self.playlog.ACTIVE = self._old_hi_active
        self._tmpdir.cleanup()

    def test_marathi_houses_and_playlog_are_isolated_from_hindi(self) -> None:
        mr_log = self.tmp / "marathi_sessions.jsonl"
        with mock.patch.dict(os.environ, {"MARATHI_SESSION_LOG": str(mr_log)}):
            self.playlog.marathi_playlog.open_log()
            c_mr = self.server.Client(None, _DummyWsWriter(), edition=self.server.MARATHI_EDITION)
            self.server.CLIENTS.add(c_mr)
            c_mr.join({"t": "join", "c": "tanvi", "house": "MRV01", "u": "abcdefghijkl"})

            self.assertIn("MRV01", self.server.MARATHI_HOUSES)
            self.assertNotIn("MRV01", self.server.HOUSES)
            self.assertEqual(len(self.playlog.marathi_playlog.SESSIONS), 1)
            self.assertEqual(len(self.playlog.SESSIONS), 0)

            ed_snap = self.server.editions_snapshot()
            self.assertEqual(ed_snap["marathi"]["online"], 1)
            self.assertEqual(ed_snap["marathi"]["houses"], 1)
            self.assertEqual(ed_snap["hindi"]["online"], 0)
            self.assertEqual(ed_snap["hindi"]["houses"], 0)

            c_mr.leave()
            self.server.CLIENTS.discard(c_mr)
            self.playlog.marathi_playlog.close_all()

        self.assertTrue(mr_log.is_file())
        content = mr_log.read_text(encoding="utf-8")
        self.assertIn('"char":"Tanvi"', content)
        self.assertIn('"e":"leave"', content)

    def test_shared_sqlite_keeps_edition_reports_and_legacy_index_isolated(self) -> None:
        access = self.tmp / "access.log"
        now_ts = time.time()
        lines = [
            {"ts": now_ts - 40, "status": 200, "request": {"client_ip": "10.0.0.1", "uri": "/"}},
            {"ts": now_ts - 35, "status": 101, "request": {"client_ip": "10.0.0.1", "uri": "/ws"}},
            {"ts": now_ts - 30, "status": 200, "request": {"client_ip": "10.0.0.2", "uri": "/marathi"}},
            {"ts": now_ts - 28, "status": 200, "request": {"client_ip": "10.0.0.4", "uri": "/"}},
            {"ts": now_ts - 25, "status": 200, "request": {"client_ip": "10.0.0.3", "uri": "/marathi"}},
            {"ts": now_ts - 20, "status": 101, "request": {"client_ip": "10.0.0.2", "uri": "/marathi-ws"}},
        ]
        access.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")

        hi_db = self.tmp / "stats.db"
        shared = self.tmp / "stats-games-v2.db"
        hi_db.write_bytes(b"fixture legacy data")
        self.server.ACCESS_LOG = str(access)
        self.server.STATS_DB = str(hi_db)
        self.server.GAME_STATS_DB = str(shared)
        self.server._launch_times = {"marathi": now_ts - 32, "portal": now_ts - 32}

        w_hi = _DummyWriter()
        self.server.serve_static(w_hi, "GET", "/api/stats", {})
        st_hi, _, body_hi = w_hi.parse()
        self.assertEqual(st_hi, "HTTP/1.1 200 OK")
        hi_payload = json.loads(body_hi.decode("utf-8"))

        w_mr = _DummyWriter()
        self.server.serve_static(w_mr, "GET", "/api/marathi/stats", {})
        st_mr, _, body_mr = w_mr.parse()
        self.assertEqual(st_mr, "HTTP/1.1 200 OK")
        mr_payload = json.loads(body_mr.decode("utf-8"))

        self.assertEqual(hi_db.read_bytes(), b"fixture legacy data")
        self.assertTrue(shared.is_file())
        self.assertEqual(hi_payload["edition"], "hindi")
        self.assertEqual(hi_payload["pages"], 1)
        self.assertEqual(hi_payload["game_sessions"], 1)

        self.assertEqual(mr_payload["edition"], "marathi")
        self.assertEqual(mr_payload["pages"], 2)
        self.assertEqual(mr_payload["distinct_visitors"], 2)
        self.assertEqual(mr_payload["game_sessions"], 1)
        self.assertEqual(mr_payload["distinct_players"], 1)
        self.assertEqual(mr_payload["game_id"], "marathi")
        self.assertEqual(mr_payload["game_name"], "Bigg Toss Marathi")
        self.assertEqual(mr_payload["launched_at"], now_ts - 32)
        self.assertEqual(mr_payload["play"]["visits"], 0)

        selected = _DummyWriter()
        self.server.serve_static(selected, "GET", "/api/stats", {"x-bt-query": "game=marathi&window=all"})
        self.assertEqual(json.loads(selected.parse()[2])["pages"], mr_payload["pages"])
        self.assertNotIn("10.0.0.4", selected.parse()[2].decode())

        combined = _DummyWriter()
        self.server.serve_static(combined, "GET", "/api/stats", {"x-bt-query": "game=all&window=all"})
        status, headers, body = combined.parse()
        self.assertEqual(status, "HTTP/1.1 200 OK")
        self.assertEqual(headers["cache-control"], "no-store")
        result = json.loads(body)
        self.assertEqual((result["game_id"], result["play"]["game_id"]), ("all", "all"))
        self.assertEqual((result["pages"], result["game_sessions"], result["distinct_ips"]), (3, 2, 3))
        self.assertNotIn("10.0.0.", body.decode())

    def test_legacy_invite_and_game_response_headers(self) -> None:
        legacy = _DummyWriter()
        self.server.serve_static(legacy, "GET", "/", {"x-bt-query": "h=ABC5&utm_source=invite"})
        status, headers, _ = legacy.parse()
        self.assertEqual(status, "HTTP/1.1 301 Moved Permanently")
        self.assertEqual(headers["location"], "/hindi?h=ABC5&utm_source=invite")
        for route, game_id in (("/", "portal"), ("/hindi", "hindi"), ("/marathi", "marathi")):
            page = _DummyWriter()
            self.server.serve_static(page, "GET", route, {})
            self.assertEqual(page.parse()[1]["x-bigtoss-game-id"], game_id)
        bad = _DummyWriter()
        self.server.serve_static(bad, "GET", "/api/stats", {"x-bt-query": "game=unknown"})
        self.assertEqual(bad.parse()[0], "HTTP/1.1 404 Not Found")

    def test_hindi_and_marathi_share_room_admission_budget(self) -> None:
        hi = self.server.Client(None, _DummyWsWriter(), edition=self.server.HINDI_EDITION)
        mr = self.server.Client(None, _DummyWsWriter(), edition=self.server.MARATHI_EDITION)
        with mock.patch.object(self.server, "MAX_TOTAL_HOUSES", 1):
            hi.join({"t": "join", "c": self.server.HINDI_EDITION.cast_ids[0], "house": "HIA01"})
            mr.join({"t": "join", "c": self.server.MARATHI_EDITION.cast_ids[0], "house": "MRA01"})
            self.assertIsNotNone(hi.ent)
            self.assertIsNone(mr.ent)
            hi.leave()
            mr.join({"t": "join", "c": self.server.MARATHI_EDITION.cast_ids[0], "house": "MRA01"})
            self.assertIsNotNone(mr.ent)
            mr.leave()


if __name__ == "__main__":
    unittest.main()
