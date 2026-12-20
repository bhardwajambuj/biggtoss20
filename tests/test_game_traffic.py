"""Contract tests for the shared, persistent traffic index."""

import gzip
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

from stats_store import ALL_GAMES, GameStatsStore, StatsStore


DAY = 86400
START = 1796472000  # 2026-12-05 12:00 UTC
GAMES = {
    "hindi": {"id": "hindi", "name": "Hindi Edition", "page_paths": ("/hindi", "/hindi/"),
              "socket_path": "/ws"},
    "marathi": {"id": "marathi", "name": "Marathi Edition", "page_paths": ("/marathi", "/marathi/"),
                "socket_path": "/marathi-ws"},
}


def event(ts, uri, ip="203.0.113.123", status=200, method="GET", headers=None, request_headers=None):
    row = {"ts": ts, "status": status, "request": {"uri": uri, "client_ip": ip}}
    if method is not None:
        row["request"]["method"] = method
    if headers is not None:
        row["resp_headers"] = headers
    if request_headers is not None:
        row["request"]["headers"] = request_headers
    return row


def lines(*rows):
    return b"".join(json.dumps(row).encode("utf-8") + b"\n" for row in rows)


def marker(game_id, name):
    return {"x-bigtoss-game-id": [game_id], "X-Bigtoss-Game-Name": [name]}


class GameTrafficTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.logs = self.root / "logs"
        self.logs.mkdir()
        self.live = self.logs / "access.log"
        self.db = self.root / "traffic.sqlite3"

    def store(self, db_path=None, launch_times=None, portal_periods=None, games=GAMES):
        store = GameStatsStore(self.live, db_path=self.db if db_path is None else db_path,
                               games=games, launch_times=launch_times, portal_periods=portal_periods)
        self.addCleanup(store.close)
        return store

    def test_strict_attribution_and_statuses(self):
        cutover = START + 10
        hi = marker("hindi", GAMES["hindi"]["name"])
        mr = marker("marathi", GAMES["marathi"]["name"])
        portal = marker("portal", "Bigg Toss")
        self.live.write_bytes(lines(
            event(START, "/?old=1", method=None),
            event(START + 1, "/hindi/", status=304, headers=hi),
            event(START + 2, "/hindi", method="HEAD"),
            event(START + 3, "/hindi", status=302),
            event(START + 4, "/hindi.html", status=301),
            event(START + 5, "/hindi", headers=mr),
            event(START + 6, "/hindi", headers=marker("hindi", "Wrong Name")),
            event(START + 7, "/hindi", headers={"X-Bigtoss-Game-Id": ["hindi", "marathi"]}),
            event(START + 8, "/ws?room=ABC", status=101, method=None),
            event(START + 9, "/ws-missing", status=101),
            event(cutover, "/", headers=portal),
            event(cutover + 1, "/"),
            event(cutover + 2, "/", headers=hi),
            event(cutover + 2, "/", headers=marker("portal", "Wrong Name")),
            event(cutover + 3, "/marathi?x=1", status=304, headers=mr),
            event(cutover + 4, "/marathi-ws", status=200, request_headers={"Upgrade": ["websocket"]}),
            event(cutover + 5, "/marathi-ws", status=200, headers={"Upgrade": ["WebSocket"], **mr}),
            event(cutover + 6, "/marathi-ws", status=101, headers={"Upgrade": ["h2c"]}),
            event(cutover + 7, "/marathi-ws/", status=101),
            event(cutover + 8, "/marathi-ws", status=101, method="HEAD"),
            event(cutover + 9, "/assets/app.js", headers=mr),
            event(cutover + 10, "/assets/app.css", ip="198.51.100.10"),
            event(cutover + 11, "/api/stats"),
            event(cutover + 13, "/marathi"),  # Future, even for All.
        ))
        store = self.store(launch_times={"marathi": cutover})
        hindi = store.collect(now_ts=cutover + 12)
        marathi = store.collect(now_ts=cutover + 12, game_id="marathi")
        root = store.collect(now_ts=cutover + 12, game_id="portal")
        site = store.collect(now_ts=cutover + 12, game_id="sitewide")
        self.assertEqual((hindi["events"], hindi["pages"], hindi["game_sessions"]), (5, 4, 1))
        self.assertEqual((marathi["events"], marathi["pages"], marathi["game_sessions"]), (2, 1, 1))
        self.assertEqual((root["events"], root["pages"]), (3, 3))
        self.assertEqual((site["events"], site["pages"], site["other_requests"]), (1, 0, 1))
        self.assertEqual(hindi["game_id"], "hindi")
        self.assertEqual(marathi["coverage"], {
            "game_id": "marathi", "launch_ts": cutover, "from": cutover + 3, "to": cutover + 5,
            "window_from": cutover, "window_to": cutover + 12, "has_events": True,
        })
        self.assertEqual(marathi["by_day"][0]["distinct"], 1)
        self.assertTrue(hindi["health"]["ready"])
        with self.assertRaises(KeyError):
            store.collect(game_id="unregistered")

    def test_ist_days_and_all_games_keep_each_edition(self):
        ist_midnight = START + 6 * 3600 + 1800  # 2026-12-06 00:00 IST
        hi = marker("hindi", GAMES["hindi"]["name"])
        mr = marker("marathi", GAMES["marathi"]["name"])
        self.live.write_bytes(lines(
            event(ist_midnight - 1, "/hindi", ip="203.0.113.50", headers=hi),
            event(ist_midnight, "/hindi", ip="203.0.113.51", headers=hi),
            event(ist_midnight + 2, "/marathi", ip="203.0.113.52", headers=mr),
        ))
        report = self.store().collect(now_ts=ist_midnight + 10, game_id=ALL_GAMES)
        by_ist = {row["t"]: row["users"] for row in report["by_ist_day"]}
        self.assertEqual(by_ist["2026-12-05"], 1)
        self.assertEqual(by_ist["2026-12-06"], 2)
        self.assertEqual(report["series"]["by_ist_day"]["timezone"], "IST")
        self.assertEqual([row["game_id"] for row in report["editions"]], ["hindi", "marathi"])
        counts = {row["game_id"]: row["pages"] for row in report["editions"]}
        self.assertEqual(counts, {"hindi": 2, "marathi": 1})

    def test_relaunch_config_applies_to_existing_index_without_replay(self):
        self.live.write_bytes(lines(
            event(START + 1, "/marathi"),
            event(START + 2, "/"),
            event(START + 3, "/", headers=marker("portal", "Bigg Toss")),
            event(START + 4, "/"),
        ))
        first = self.store()
        self.assertEqual(first.collect(now_ts=START + 5, game_id="marathi")["pages"], 1)
        self.assertEqual(first.collect(now_ts=START + 5, game_id="portal")["pages"], 1)
        first.close()
        revised = self.store(launch_times={"marathi": START + 3, "portal": START + 4})
        with mock.patch.object(revised, "_parse_traffic", side_effect=AssertionError("unexpected replay")):
            self.assertEqual(revised.collect(now_ts=START + 5, game_id="marathi")["pages"], 0)
            portal = revised.collect(now_ts=START + 5, game_id="portal")
            self.assertEqual((portal["from"], portal["pages"]), (START + 3, 2))
            self.assertEqual(revised.collect(now_ts=START + 5)["pages"], 1)

    def test_all_games_deduplicates_traffic_and_excludes_portal_and_prelaunch_events(self):
        launch = START + 10
        shared, marathi_only = "203.0.113.23", "203.0.113.24"
        original = lines(
            event(START, "/", ip=shared),                     # historical Hindi root
            event(START + 1, "/marathi", ip="203.0.113.25"),   # before Marathi launch
            event(launch, "/", ip="203.0.113.26"),            # portal
            event(launch, "/ws", ip=shared, status=101),
            event(launch + 1, "/marathi", ip=shared),
            event(launch + 2, "/marathi", ip=marathi_only),
            event(launch + 3, "/marathi-ws", ip=shared, status=101),
            event(launch + 4, "/how-to-play"),
        )
        self.live.write_bytes(original)
        store = self.store(launch_times={"marathi": launch})
        report = store.collect(now_ts=launch + 5, game_id=ALL_GAMES)
        self.assertEqual(report["game_id"], ALL_GAMES)
        self.assertEqual((report["events"], report["pages"], report["game_sessions"]), (5, 3, 2))
        self.assertEqual((report["distinct_visitors"], report["distinct_players"], report["distinct_ips"]), (2, 1, 2))
        self.assertEqual(report["hourly_active"][0]["users"], 2)
        self.assertEqual(report["by_day"][0]["users"], 2)
        self.assertEqual(self.live.read_bytes(), original)

    def test_existing_index_keeps_tagged_traffic_after_display_name_changes(self):
        hi = marker("hindi", GAMES["hindi"]["name"])
        mr = marker("marathi", GAMES["marathi"]["name"])
        renamed = {
            "hindi": {**GAMES["hindi"], "name": "Hindi Edition (New Title)"},
            "marathi": {**GAMES["marathi"], "name": "Marathi Edition (New Title)"},
        }
        new_name = renamed["hindi"]["name"]
        portal_periods = ((START, None),)
        self.live.write_bytes(lines(
            event(START + 1, "/hindi", headers=hi),
            event(START + 2, "/ws", status=101, headers=hi),
            event(START + 3, "/", headers=hi),  # stable ID overrides the portal period
            event(START + 4, "/marathi", headers=mr),
            event(START + 5, "/hindi", headers={"X-Bigtoss-Game-Name": [GAMES["hindi"]["name"]]}),
            event(START + 6, "/hindi", headers={"X-Bigtoss-Game-Name": [new_name]}),
            event(START + 7, "/hindi", headers=marker("unknown", new_name)),
            event(START + 8, "/hindi", headers=marker("marathi", new_name)),
            event(START + 9, "/", headers=marker("unknown", "Bigg Toss")),
            event(START + 10, "/", headers=marker("portal", "Old Portal Title")),
            event(START + 11, "/"),
            event(START + 12, "/", headers={"X-Bigtoss-Game-Name": ["Bigg Toss"]}),
            event(START + 13, "/hindi"),
            event(START + 14, "/marathi", headers=hi),
        ))
        prior = self.store(portal_periods=portal_periods)
        self.assertEqual(prior.collect("1s", now_ts=START + 6)["pages"], 1)
        self.assertEqual(prior.collect("1s", now_ts=START + 7)["pages"], 0)
        prior.close()

        updated = self.store(games=renamed, portal_periods=portal_periods)
        with mock.patch.object(updated, "_parse_traffic", side_effect=AssertionError("unexpected replay")):
            hindi = updated.collect(now_ts=START + 15)
            self.assertEqual((hindi["pages"], hindi["game_sessions"], hindi["from"]), (4, 1, START + 1))
            self.assertEqual(updated.collect("1s", now_ts=START + 6)["pages"], 0)
            self.assertEqual(updated.collect("1s", now_ts=START + 7)["pages"], 1)
            self.assertEqual(updated.collect(now_ts=START + 15, game_id="marathi")["pages"], 1)
            self.assertEqual(updated.collect(now_ts=START + 15, game_id="portal")["pages"], 3)

    def test_portal_periods_are_half_open_and_explicit_root_identity_wins(self):
        hi = marker("hindi", GAMES["hindi"]["name"])
        mr = marker("marathi", GAMES["marathi"]["name"])
        portal = marker("portal", "Bigg Toss")
        self.live.write_bytes(lines(
            event(START + 1, "/"),
            event(START + 2, "/", headers=portal),  # positive marker before launch
            event(START + 3, "/", headers=marker("portal", "Unknown")),
            event(START + 4, "/?utm=campaign"),  # first epoch start
            event(START + 5, "/", headers=hi),   # explicit Hindi inside portal epoch
            event(START + 6, "/"),
            event(START + 7, "/"),               # end excluded: Hindi after rollback
            event(START + 8, "/", headers=portal),
            event(START + 9, "/", headers=marker("unknown", "Bigg Toss")),
            event(START + 10, "/"),              # another deploy
            event(START + 11, "/", headers=mr),
            event(START + 12, "/hindi", headers=portal),
            event(START + 12, "?no-path=1", headers=portal),
            event(START + 13, "/"),
        ))
        periods = ((START + 4, START + 7), (START + 10, None))
        store = self.store(launch_times={"portal": START + 3}, portal_periods=periods)
        p = store.collect(now_ts=START + 14, game_id="portal")
        h = store.collect(now_ts=START + 14)
        self.assertEqual((p["pages"], p["from"], p["to"]), (7, START + 2, START + 13))
        self.assertEqual((h["pages"], h["from"], h["to"]), (3, START + 1, START + 7))
        self.assertEqual(store.collect(now_ts=START + 14, game_id="marathi")["events"], 0)
        self.assertEqual(store.collect(now_ts=START + 14, game_id="sitewide")["events"], 0)
        store.close()
        rolled_back = self.store(launch_times={"portal": START + 3}, portal_periods=())
        self.assertEqual(rolled_back.collect(now_ts=START + 14, game_id="portal")["pages"], 3)
        self.assertEqual(rolled_back.collect(now_ts=START + 14)["pages"], 7)

    def test_gap_requires_in_window_traffic_for_the_same_game(self):
        launch = START + DAY + 100
        self.live.write_bytes(lines(
            event(START + DAY + 1, "/marathi"),  # before launch
            event(launch + 1, "/marathi"),        # before requested window
            event(launch + 34, "/marathi", method="HEAD"),
            event(launch + 35, "/hindi"),
            event(launch + 36, "/"),
            event(launch + 37, "/assets/game.js"),
            event(launch + 41, "/marathi"),       # after now
        ))
        play = {"daily": [{"t": "2026-12-%02d" % day, "visits": 1} for day in (5, 6, 7)]}
        store = self.store(launch_times={"marathi": launch})
        missing = store.collect("10s", play, launch + 40, "marathi")
        equal = store.collect("10s", play, launch + 41, "marathi")
        present = store.collect("10s", play, launch + 42, "marathi")
        self.assertEqual(missing["events"], 0)
        self.assertIsNone(missing["coverage"]["from"])
        self.assertEqual(missing["health"]["gap_days"], ["2026-12-06"])
        self.assertEqual(equal["health"]["gap_days"], ["2026-12-06"])
        self.assertEqual(present["events"], 1)
        self.assertEqual(present["health"]["gap_days"], [])

    def test_rolling_partial_utc_buckets_and_no_prelaunch_zeros(self):
        launch = START + 30 * 60 + .25
        now = launch + 2 * 3600
        self.live.write_bytes(lines(
            event(launch - .25, "/marathi"),
            event(launch, "/marathi"),
            event(now - .01, "/marathi", ip="192.0.2.1"),
            event(now, "/marathi", ip="192.0.2.3"),
            event(now + .01, "/marathi", ip="192.0.2.2"),
        ))
        store = self.store(launch_times={"marathi": launch})
        payload = store.collect("24h", now_ts=now, game_id="marathi")
        rows = payload["by_hour"]
        self.assertEqual(payload["series"]["by_hour"]["timezone"], "UTC")
        self.assertEqual(payload["series"]["by_hour"]["bucket_seconds"], 3600)
        self.assertEqual([row["users"] for row in rows], [1, 0, 1])
        self.assertEqual((rows[0]["t"], rows[0]["from"], rows[-1]["to"]),
                         ("2026-12-05 12:00", launch, now))
        self.assertEqual([row["partial"] for row in rows], [True, False, True])
        self.assertEqual(payload["coverage"]["window_from"], launch)
        self.assertEqual(store.collect("24h", now_ts=launch - 1, game_id="marathi")["by_hour"], [])

    def test_cutoff_at_utc_boundary_does_not_create_zero_width_buckets(self):
        midnight = START + 12 * 3600
        self.live.write_bytes(lines(
            event(midnight - 3600, "/hindi"),
            event(midnight - .01, "/ws", status=101),
            event(midnight, "/hindi"),
        ))
        store = self.store()
        play = {"daily": [{"t": "2026-12-06", "visits": 1}]}
        payload = store.collect("1h", now_ts=midnight, play_stats=play)
        self.assertEqual(payload["events"], 2)
        self.assertEqual(payload["health"]["gap_days"], [])
        for key in ("hourly_active", "by_hour", "by_day"):
            self.assertEqual(len(payload[key]), 1)
            self.assertEqual(payload[key][0]["from"], midnight - 3600)
            self.assertEqual(payload[key][0]["to"], midnight)
        self.assertFalse(payload["by_hour"][0]["partial"])
        self.assertEqual(store.collect("0s", now_ts=midnight)["by_hour"], [])

    def test_all_series_remain_exact_and_retain_oldest_and_newest(self):
        # Use a UTC-aligned starting bucket so two separate hours share
        # one coarse bucket, but a repeated address must still count once.
        old = (START // (7 * DAY)) * (7 * DAY)
        now = old + 600 * DAY + 100
        self.live.write_bytes(lines(
            event(old, "/hindi"),
            event(old + 3600, "/ws", status=101),
            event(old + 7200, "/hindi", ip="198.51.100.1"),
            event(now - 1, "/hindi"),
            event(now, "/hindi"),
        ))
        payload = self.store().collect(now_ts=now)
        self.assertEqual((payload["events"], payload["from"], payload["to"]), (4, old, now - 1))
        self.assertEqual(payload["distinct_ips"], 2)
        for key in ("hourly_active", "by_hour", "by_day"):
            self.assertTrue(payload["series"][key]["coarsened"])
            self.assertTrue(payload["series"][key]["exact"])
            self.assertLessEqual(len(payload[key]), 360)
            self.assertEqual(payload[key][0]["users"], 2)
            self.assertEqual(payload[key][0]["from"], old)
            self.assertEqual(payload[key][-1]["users"], 1)
            self.assertEqual(payload[key][-1]["to"], now)
        self.assertEqual(payload["hour_bucket_seconds"], payload["series"]["by_hour"]["bucket_seconds"])
        self.assertEqual(payload["day_bucket_seconds"], payload["series"]["by_day"]["bucket_seconds"])

    def test_incremental_rotation_exact_duplicate_and_persistence(self):
        first = lines(event(START, "/hindi"))
        repeated = lines(event(START + 10, "/hindi"))
        self.live.write_bytes(first)
        store = self.store()
        self.assertEqual(store.refresh()["events_added"], 1)
        self.assertEqual(store.refresh()["files_read"], 0)
        with self.live.open("ab") as fh:
            fh.write(repeated + repeated)  # two genuine identical rows in one stream
        archive = self.logs / "access-2026-12-05T12-00-00.000-size.log"
        self.live.rename(archive)
        compressed = Path(str(archive) + ".gz")
        compressed.write_bytes(gzip.compress(first + repeated + repeated))
        self.live.write_bytes(lines(event(START + 20, "/marathi")))
        before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in (self.live, archive, compressed)}

        report = store.refresh()
        self.assertEqual(report["events_added"], 3)
        self.assertIn(compressed.name, report["duplicate_files"])
        self.assertEqual(store.collect(now_ts=START + 25)["events"], 3)
        self.assertEqual(store.collect(now_ts=START + 25, game_id="marathi")["events"], 1)
        self.assertEqual({p: (p.read_bytes(), p.stat().st_mtime_ns) for p in before}, before)
        store.close()

        archive.rename(self.root / archive.name)
        compressed.rename(self.root / compressed.name)
        reopened = self.store()
        self.assertEqual(reopened.refresh()["files_read"], 0)
        retained = reopened.collect(now_ts=START + 25)
        self.assertEqual(retained["events"], 3)
        self.assertNotIn("203.0.113.123", json.dumps(retained))
        reopened.close()
        self.assertNotIn(b"203.0.113.123", self.db.read_bytes())

    def test_gzip_rotation_catches_up_and_does_not_infer_overlap_by_event(self):
        first = lines(event(START, "/hindi"))
        repeated = lines(event(START + 5, "/hindi"))
        self.live.write_bytes(first)
        store = self.store()
        store.refresh()
        self.live.rename(self.root / "old-live")
        roll = self.logs / "access-2026-12-05T12-00-00.000-size.log.gz"
        roll.write_bytes(gzip.compress(first + repeated))
        # Nonidentical file with an overlapping row (not a whole archive or
        # a known retired-live prefix) is not sufficient deduplication evidence.
        other = self.logs / "access.log-2026-12-04"
        other.write_bytes(repeated + lines(event(START - 10, "/hindi")))
        self.assertEqual(store.collect(now_ts=START + 20)["events"], 4)

    def test_active_live_copy_deduplicates_before_and_after_live_scan(self):
        first = lines(event(START, "/hindi"))
        second = lines(event(START + 1, "/hindi"))
        for archive_first in (True, False):
            with self.subTest(archive_first=archive_first):
                logs = self.root / str(archive_first)
                logs.mkdir()
                live = logs / "access.log"
                archive = logs / "access.log-2026-12-04.gz"
                live.write_bytes(first)
                store = GameStatsStore(live, db_path=self.root / ("%s.db" % archive_first), games=GAMES)
                self.addCleanup(store.close)
                self.assertEqual(store.refresh()["events_added"], 1)
                inode = live.stat().st_ino
                with live.open("ab") as fh:
                    fh.write(second)
                archive.write_bytes(gzip.compress(first + second))
                if archive_first:
                    # The exact copy has appeared but the scan hasn't noticed
                    # the live name yet. Its suffix must be counted only once.
                    with mock.patch("stats_store.backup_logs.log_files", return_value=[str(archive)]):
                        self.assertEqual(store.refresh()["events_added"], 1)
                    self.assertEqual(store.refresh()["events_added"], 0)
                else:
                    self.assertEqual(store.refresh()["events_added"], 1)
                    self.assertEqual(store.refresh()["events_added"], 0)
                self.assertEqual(store.collect(now_ts=START + 2)["events"], 2)
                self.assertEqual(live.read_bytes(), first + second)
                self.assertEqual(live.stat().st_ino, inode)

    def test_shorter_active_live_copy_between_checkpoints(self):
        first = lines(event(START, "/hindi"))
        second = lines(event(START + 1, "/hindi"))
        self.live.write_bytes(first)
        store = self.store()
        self.assertEqual(store.refresh()["events_added"], 1)
        with self.live.open("ab") as fh:
            fh.write(second + second)  # genuine repeated bytes inside one log
        prefix = self.logs / "access.log-2026-12-04.gz"
        prefix.write_bytes(gzip.compress(first + second))
        newest = self.logs / "access.log-2026-12-05"
        newest.write_bytes(first + second + second)
        refreshed = store.refresh()
        self.assertEqual(refreshed["events_added"], 2)
        self.assertIn(prefix.name, refreshed["duplicate_files"])
        self.assertIn(newest.name, refreshed["duplicate_files"])
        self.assertEqual(store.collect(now_ts=START + 2)["events"], 3)

    def test_shorter_copy_of_retired_live_between_checkpoints(self):
        prefix = lines(event(START, "/hindi"), event(START + 1, "/hindi"))
        full = prefix + lines(event(START + 2, "/hindi"))
        for compressed in (False, True):
            with self.subTest(compressed=compressed):
                logs = self.root / str(compressed)
                logs.mkdir()
                live = logs / "access.log"
                db = self.root / ("%s.db" % compressed)
                live.write_bytes(full)
                store = GameStatsStore(live, db_path=db, games=GAMES)
                self.assertEqual(store.refresh()["events_added"], 3)
                store.close()

                short = logs / "access.log-2026-12-04.gz"
                short.write_bytes(gzip.compress(prefix))
                rotated = logs / ("access.log-2026-12-05" + (".gz" if compressed else ""))
                if compressed:
                    live.rename(self.root / "previous-live")
                    rotated.write_bytes(gzip.compress(full))
                else:
                    live.rename(rotated)
                live.write_bytes(lines(event(START + 3, "/hindi")))
                before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in (short, rotated, live)}

                store = GameStatsStore(live, db_path=db, games=GAMES)
                self.addCleanup(store.close)
                report = store.refresh()
                self.assertEqual(report["events_added"], 1)
                self.assertIn(short.name, report["duplicate_files"])
                self.assertIn(rotated.name, report["duplicate_files"])
                self.assertEqual(store.collect(now_ts=START + 4)["pages"], 4)
                self.assertEqual({p: (p.read_bytes(), p.stat().st_mtime_ns) for p in before}, before)

    def test_partial_live_and_corrupt_archive_retry_without_losing_index(self):
        one = lines(event(START, "/hindi"))
        two = lines(event(START + 1, "/marathi"))
        self.live.write_bytes(one + two[:20])
        archive = self.logs / "access.log-2026-12-04.gz"
        good = gzip.compress(lines(event(START - 60, "/hindi")))
        archive.write_bytes(good[:-5])
        store = self.store()
        first = store.refresh()
        self.assertEqual(first["events_added"], 1)
        self.assertEqual(first["corrupt_files"], [archive.name])
        self.assertFalse(first["ready"])
        self.assertEqual(first["bad_lines"], 0)
        with self.live.open("ab") as fh:
            fh.write(two[20:])
        with archive.open("ab") as fh:
            fh.write(good[-5:])
        fixed = store.refresh()
        self.assertTrue(fixed["ready"])
        self.assertEqual(fixed["events_added"], 2)
        self.assertEqual(store.collect(now_ts=START + 10)["events"], 2)
        self.assertEqual(store.collect(now_ts=START + 10, game_id="marathi")["events"], 1)

    def test_valid_gzip_with_chopped_json_is_not_indexed_until_complete(self):
        self.live.write_bytes(lines(event(START, "/hindi")))
        archive = self.logs / "access.log-2026-12-04.gz"
        first = lines(event(START - 2, "/hindi"))
        last = lines(event(START - 1, "/hindi")).rstrip(b"\n")
        chopped = gzip.compress(first + last[:-5])
        archive.write_bytes(chopped)
        mtime = archive.stat().st_mtime_ns
        store = self.store()
        for _ in range(2):
            pending = store.collect(now_ts=START + 1)
            self.assertFalse(pending["health"]["ready"])
            self.assertEqual(pending["health"]["incomplete_files"], [archive.name])
            self.assertEqual(pending["health"]["bad_lines"], 0)
            self.assertEqual(pending["pages"], 1)
            self.assertEqual((archive.read_bytes(), archive.stat().st_mtime_ns), (chopped, mtime))

        # A complete JSON object at EOF is valid even without a newline.
        archive.rename(self.root / "previous-chopped.gz")
        complete = gzip.compress(first + last)
        archive.write_bytes(complete)
        fixed = store.collect(now_ts=START + 1)
        self.assertTrue(fixed["health"]["ready"])
        self.assertEqual(fixed["health"]["incomplete_files"], [])
        self.assertEqual(fixed["health"]["bad_lines"], 0)
        self.assertEqual(fixed["pages"], 3)
        self.assertEqual(store.collect(now_ts=START + 1)["pages"], 3)
        self.assertEqual(archive.read_bytes(), complete)

    def test_unsafe_legacy_and_foreign_paths_are_not_modified(self):
        self.live.write_bytes(lines(event(START, "/hindi")))
        legacy_path = self.root / "custom-legacy.db"
        legacy = StatsStore(str(self.live), str(legacy_path))
        self.addCleanup(legacy.close)
        legacy.refresh()
        legacy.close()
        foreign = self.root / "foreign.sqlite3"
        with closing(sqlite3.connect(str(foreign))) as conn:
            with conn:
                conn.execute("CREATE TABLE history (value TEXT)")
                conn.execute("INSERT INTO history VALUES ('do not change')")
        link = self.root / "hardlink.sqlite3"
        os.link(self.live, link)
        symlink = self.root / "symlink.sqlite3"
        symlink.symlink_to(legacy_path)
        forbidden_name = self.logs / "access.log-2026-12-05"
        protected = (self.live, legacy_path, foreign, link, symlink)
        before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in protected}
        for path in (*protected, forbidden_name):
            with self.subTest(path=path.name):
                result = self.store(db_path=path).collect(now_ts=START + 1)
                self.assertEqual(result["events"], 1)
                self.assertEqual(result["health"]["db_mode"], "memory")
                self.assertFalse(result["health"]["ready"])
                self.assertTrue(result["health"]["warnings"])
        self.assertFalse(forbidden_name.exists())
        self.assertEqual({p: (p.read_bytes(), p.stat().st_mtime_ns) for p in protected}, before)

    def test_default_is_persistent_and_unrelated_sidecar_is_preserved(self):
        self.live.write_bytes(lines(event(START, "/hindi")))
        store = GameStatsStore(self.live)
        self.addCleanup(store.close)
        self.assertTrue(store.refresh()["ready"])
        self.assertEqual(store.refresh()["log_files"], 1)
        index = Path(store._db_path)
        store.close()
        sidecar = Path(str(index) + "-wal")
        # A misconfigured history file with a SQLite sidecar's filename must
        # not be claimed by SQLite, even if the main game index is legitimate.
        original = b'{"event":"existing history"}\n'
        sidecar.write_bytes(original)
        refused = GameStatsStore(self.live)
        self.addCleanup(refused.close)
        self.assertEqual(refused.collect(now_ts=START + 1)["health"]["db_mode"], "memory")
        self.assertEqual(sidecar.read_bytes(), original)

    def test_interrupted_publication_leaves_destination_free_for_retry(self):
        self.live.write_bytes(lines(event(START, "/hindi")))
        original = self.live.read_bytes()

        def interrupted(staging, destination):
            self.assertFalse(Path(destination).exists())
            with closing(sqlite3.connect(staging)) as conn:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM index_meta").fetchone()[0], 1)
            raise OSError("fixture: interrupted before publication")

        with mock.patch.object(GameStatsStore, "_publish_exclusive", side_effect=interrupted):
            self.assertEqual(self.store().refresh()["db_mode"], "memory")
        self.assertFalse(self.db.exists())
        self.assertTrue(self.store().refresh()["ready"])
        self.assertEqual(self.live.read_bytes(), original)

    def test_publication_never_replaces_a_concurrent_destination(self):
        self.live.write_bytes(lines(event(START, "/hindi")))
        original = b"existing history from a competing owner\n"
        publish = GameStatsStore._publish_exclusive

        def competing_writer(staging, destination):
            Path(destination).write_bytes(original)
            publish(staging, destination)

        with mock.patch.object(GameStatsStore, "_publish_exclusive", side_effect=competing_writer):
            result = self.store().refresh()
        self.assertEqual(result["db_mode"], "memory")
        self.assertEqual(self.db.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
