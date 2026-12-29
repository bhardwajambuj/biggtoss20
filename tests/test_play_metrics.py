"""Replay, attribution and rolling-window behavior of the play report."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import backup_logs
import playlog


ALICE = "abcdefghijkl"
BOB = "pqrstuvwxyza"
CAROL = "cdefghijklmn"

# Exact JSONL emitted by 9ecfb1f's Marathi PlayLog with a 10.0 boot clock,
# then start/switch/tick/end at 11.0/12.0/13.0/14.0, respectively.
MARATHI_V1 = (
    b'{"e":"boot","ts":10.0,"v":1}\n'
    b'{"e":"join","ts":11.0,"sid":"2710-1","u":"abcdefghijkl","house":"ABCDE","pub":0,"char":"Tanvi","n":1}\n'
    b'{"e":"char","ts":12.0,"sid":"2710-1","char":"Raqesh"}\n'
    b'{"e":"tick","ts":13.0}\n'
    b'{"e":"leave","ts":14.0,"sid":"2710-1","dur":3.0,"trp":10,"slaps":2,"n":0}\n'
)


def _when(t, fn, *args, **kwargs):
    with mock.patch("playlog.time.time", return_value=t):
        return fn(*args, **kwargs)


def _row(kind, ts, game=None, *, label=None, **fields):
    event = {"e": kind, "ts": ts, **fields}
    if game:
        event.update(game_id=game, game_name=label if label is not None else playlog.GAME_NAMES[game])
    return (json.dumps(event) + "\n").encode()


class PlayMetricsTests(unittest.TestCase):
    def setUp(self):
        self.log = playlog.PlayLog("TEST_PLAY_LOG", "test.jsonl")
        self.addCleanup(self.log.reset_for_tests)

    def play(self, start, end, pid=ALICE, house="ABCDE", char="X", switches=()):
        session = _when(start, self.log.start, pid, house, True, char, 1)
        for at, picked in switches:
            _when(at, self.log.switch, session, picked)
        if end is not None:
            _when(end, self.log.end, session)
        return session

    def test_rolling_window_counts_starts_and_splits_play_at_utc_midnight(self):
        midnight = 86400
        self.play(midnight - 10, midnight + 20)
        self.play(midnight, midnight + 5, pid="")
        self.play(midnight + 15, midnight + 16, pid=BOB, char="NotYet")
        s = self.log.stats(midnight - 5, now_ts=midnight + 15)
        self.assertEqual((s["window_since"], s["until"]), (midnight - 5, midnight + 15))
        self.assertEqual((s["visits"], s["visits_with_play"], s["untracked_visits"]), (1, 2, 1))
        self.assertEqual((s["total_play"], s["avg_play"], s["median_play"]), (25, 12.5, 12.5))
        self.assertEqual(
            [(d["t"], d["visits"], d["visits_with_play"], d["avg_play"], d["total_play"]) for d in s["daily"]],
            [("1970-01-02", 1, 2, 10.0, 20), ("1970-01-01", 0, 1, 5.0, 5)],
        )
        self.assertEqual(s["playing_now"], 1)
        self.assertEqual([(h["joins"], h["peak"], h["open"]) for h in s["house_list"]], [(1, 2, 20)])
        self.assertEqual(s["houses_started"], 0)
        self.assertEqual(s["characters"], [{"char": "X", "picks": 1, "visits": 2, "players": 2, "play": 25}])

    def test_one_cutoff_for_active_time_and_future_actions(self):
        self.play(120, None, switches=[(130, "Y"), (140, "Future")])
        self.play(150, None, pid=BOB, char="Future")
        with mock.patch("playlog.time.time", side_effect=[140, AssertionError("extra clock read")]) as clock:
            s = self.log.stats()
        self.assertEqual(clock.call_count, 1)
        self.assertEqual((s["total_play"], s["playing_now"], s["recent"][0]["char"]), (20, 1, "Y"))
        self.assertEqual({c["char"]: (c["picks"], c["play"]) for c in s["characters"]}, {"X": (1, 10), "Y": (1, 10)})
        empty_lists = self.log.stats(recent=0, now_ts=140)
        self.assertEqual((empty_lists["recent"], empty_lists["house_list"]), ([], []))

    def test_deduplicates_time_across_houses_and_connections_but_not_unknowns(self):
        self.play(100, 180, switches=[(140, "Y")])
        self.play(110, 170, char="Z", switches=[(125, "X")])
        self.play(120, 200, house="OTHER", char="C")
        self.play(115, 135, pid="", char="U")
        self.play(115, 135, pid=None, char="U")
        s = self.log.stats(now_ts=201)
        self.assertEqual((s["visits"], s["players"], s["untracked_visits"]), (3, 1, 2))
        self.assertEqual((s["total_play"], s["median_play"], s["max_together"], s["shared_houses"]), (140, 20, 3, 1))
        self.assertEqual([(h["code"], h["joins"], h["players"], h["peak"], h["play"]) for h in s["house_list"]],
                         [("OTHER", 1, 1, 1, 80), ("ABCDE", 4, 3, 3, 120)])
        self.assertEqual(
            {c["char"]: (c["picks"], c["players"], c["play"]) for c in s["characters"]},
            {"X": (2, 1, 40), "Y": (1, 1, 40), "Z": (1, 1, 0), "C": (1, 1, 20), "U": (2, 2, 40)},
        )
        self.assertEqual(s["top_char"], "U", "same pick count and time ties break by character name")

    def test_zero_time_picks_and_reopened_houses_do_not_create_concurrency(self):
        self.play(10, 20)
        self.play(14, 14, pid=BOB, char="Blink", switches=[(14, "X")])
        self.play(20, 30, pid=CAROL)
        self.play(31, 32, pid=BOB)
        instant = self.play(40, 40, pid="", char="Instant")
        s = self.log.stats(now_ts=50)
        self.assertNotIn(instant["sid"], self.log.ACTIVE)
        self.assertEqual((s["visits"], s["visits_with_play"], s["total_play"]), (4, 3, 21))
        self.assertEqual((s["houses"], s["shared_houses"], s["max_together"]), (4, 0, 1))
        self.assertEqual([(h["t"], h["peak"], h["joins"]) for h in s["house_list"]],
                         [(40, 0, 1), (31, 1, 1), (20, 1, 1), (10, 1, 2)])
        char = {c["char"]: c for c in s["characters"]}
        self.assertEqual((char["Blink"]["picks"], char["Blink"]["play"]), (1, 0))
        self.assertEqual(char["X"]["picks"], 4)

    def test_cohorts_are_disjoint_for_all_and_rolling_windows(self):
        self.play(100, 160, pid=ALICE)
        self.play(1960, 1990, pid=ALICE)  # inclusive 30-minute reconnect: no new visit
        self.play(3791, 3800, pid=ALICE)
        self.play(50, 60, pid=BOB)
        self.play(3800, 3810, pid=BOB)
        self.play(3900, 3910, pid=CAROL)
        self.play(3900, 3910, pid="")
        for lower, expected_visits in [(None, 6), (100, 5), (3700, 4)]:
            with self.subTest(since=lower):
                s = self.log.stats(lower, now_ts=4000)
                self.assertEqual((s["visits"], s["players"], s["new_players"], s["returning_players"], s["returning_pct"]),
                                 (expected_visits, 3, 1, 2, 67))
                self.assertEqual((s["daily"][0]["new_players"], s["daily"][0]["returning"]), (1, 2))

    def test_ist_days_retention_and_weekday_heatmap(self):
        midnight = 86400 - playlog._IST  # 1970-01-02 00:00 IST
        self.play(midnight - 1800, midnight + 600)
        self.play(midnight - 1700, midnight - 1600, pid=BOB)
        later = midnight + 3 * 86400
        s = self.log.stats(now_ts=later)
        self.assertEqual(
            {row["t"]: row["total_play"] for row in s["ist_daily"]},
            {"1970-01-01": 1900, "1970-01-02": 600},
        )
        self.assertEqual(sum(row["total_play"] for row in s["daily"]), 2500)
        rates = {row["day"]: (row["returned"], row["eligible"], row["pct"]) for row in s["retention"]["days"]}
        self.assertEqual(rates[2], (1, 2, 50))
        self.assertEqual(rates[7][1], 0)
        self.assertIsNone(rates[7][2])
        heat = s["activity_heatmap"]
        self.assertEqual(heat["weekdays"][0], "Monday")
        self.assertEqual(heat["players"][3][23], 2.0)  # Thursday 23:00 IST, both players
        self.assertEqual(heat["players"][4][0], 1.0)  # Friday 00:00 IST
        self.assertEqual(heat["players"][6][10], 0.0)  # Sunday is inside the window
        self.assertEqual(heat["samples"][6][10], 1)
        self.assertIsNone(heat["players"][0][10])  # the next Monday has not started
        self.assertIsNone(heat["players"][3][10])

    def test_daily_has_no_sixty_day_cap(self):
        for day in range(65):
            self.play(day * 86400 + 1, day * 86400 + 2)
        s = self.log.stats(now_ts=65 * 86400)
        self.assertEqual((len(s["daily"]), s["daily"][-1]["t"], s["visits"]), (65, "1970-01-01", 65))


class CombinedPlayMetricsTests(unittest.TestCase):
    def setUp(self):
        self.hindi, self.marathi = (
            playlog.PlayLog("TEST_PLAY_LOG", f"{edition}.jsonl", edition)
            for edition in ("hindi", "marathi")
        )
        for log in (self.hindi, self.marathi):
            self.addCleanup(log.reset_for_tests)
            log.storage = "home"

    def play(self, log, start, end, pid):
        r = _when(start, log.start, pid, "ABCDEF", False, "Housemate", 1)
        _when(end, log.end, r)

    def test_exact_pooled_durations_and_cross_edition_repeat(self):
        self.play(self.hindi, 100, 160, ALICE)
        self.play(self.marathi, 140, 200, ALICE)
        self.play(self.hindi, 215, 235, BOB)
        self.play(self.marathi, 5000, 5040, BOB)
        self.play(self.hindi, 5010, 5020, "")
        s = playlog.combined_stats((self.hindi, self.marathi), now_ts=5100)
        self.assertEqual((s["visits"], s["visits_with_play"], s["players"]), (4, 4, 2))
        self.assertEqual((s["returning_players"], s["returning_pct"], s["new_players"]), (1, 50, 1))
        self.assertTrue(all(log.stats(now_ts=5100)["returning_players"] == 0 for log in (self.hindi, self.marathi)))
        self.assertEqual((s["total_play"], s["avg_play"], s["median_play"]), (170, 42.5, 30))
        self.assertEqual((s["houses"], s["shared_houses"]), (5, 0), "room codes are edition-local")
        self.assertEqual({row["code"] for row in s["house_list"]}, {"AB***"})
        expected_names = {playlog.GAME_NAMES["hindi"], playlog.GAME_NAMES["marathi"]}
        self.assertEqual({row["game_name"] for row in s["house_list"]}, expected_names)
        self.assertEqual(s["recent"][-1]["houses"], 2)
        self.assertEqual({row["char"] for row in s["characters"]},
                         {f"Housemate · {game}" for game in expected_names})

    def test_combined_return_counts_either_edition_on_the_next_ist_day(self):
        midnight = 86400 - playlog._IST
        self.play(self.hindi, midnight - 100, midnight - 40, ALICE)
        self.play(self.marathi, midnight + 100, midnight + 140, ALICE)
        s = playlog.combined_stats((self.hindi, self.marathi), now_ts=midnight + 3 * 86400)
        d2 = next(row for row in s["retention"]["days"] if row["day"] == 2)
        self.assertEqual((d2["returned"], d2["eligible"], d2["pct"]), (1, 1, 100))
        hindi = self.hindi.stats(now_ts=midnight + 3 * 86400)
        alone = next(row for row in hindi["retention"]["days"] if row["day"] == 2)
        self.assertEqual((alone["returned"], alone["eligible"]), (0, 1))

    def test_launch_and_window_clip_carry_in_and_report_unavailable_tracking(self):
        self.marathi.storage = "off"
        self.play(self.marathi, 100, 180, ALICE)
        self.play(self.hindi, 145, 153, BOB)
        s = playlog.combined_stats((self.hindi, self.marathi), since=130, now_ts=170, launches={"marathi": 140})
        self.assertEqual((s["visits"], s["visits_with_play"], s["total_play"], s["median_play"]), (1, 2, 38, 19))
        self.assertEqual(s["unavailable_games"], [self.marathi.game_name])
        self.assertTrue(s["tracking"])
        self.assertEqual(s["houses_started"], 1)


class PlayReplayTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.hindi = self.root / "sessions.jsonl"
        self.marathi = self.root / "marathi_sessions.jsonl"
        self.legacy = (
            b'{"e":"boot","ts":10,"v":1}\n'
            b'{"e":"join","ts":11,"sid":"old-1","u":"abcdefghijkl","house":"ABCDE","pub":1,"char":"Old","n":1}\n'
            b'{"e":"tick","ts":21}\n'
        )

    def _open(self, edition, path, prepared_backup=None, env_var="TEST_PLAY_LOG"):
        log = playlog.PlayLog(env_var, path.name, game_id=edition)
        self.addCleanup(log.reset_for_tests)
        with mock.patch.dict(os.environ, {env_var: str(path)}):
            _when(1000, log.open_log, prepared_backup=prepared_backup, strict=prepared_backup is not None)
        return log

    def test_legacy_binding_and_mixed_recovery_ignore_unattributable_events(self):
        mixed = self.legacy + b"".join([
            b'{"e":"tick","ts":998,"game_id":"unknown","game_name":"Bigg Toss Hindi"}\n',
            b'{"e":"char","ts":19,"sid":"old-1","char":"Foreign","game_id":"hindi"}\n',
            b'{"e":"leave","ts":998,"sid":"old-1","dur":987,"game_name":"Bigg Toss Marathi"}\n',
            b'["broken"]\n{"e":"tick","ts":NaN}\n\xff\n',
            _row("boot", 22, "hindi", v=2),
            _row("join", 23, "hindi", sid="hindi-1", u=ALICE, house="ABCDE", pub=1, char="New"),
            _row("char", 24, "hindi", sid="hindi-1", char="Newer"),
            _row("tick", 33, "hindi"),
            b'{"e":"tick","ts":200,"game_id":"unknown","game_name":"Bigg Toss Hindi"}\n',
        ])
        self.hindi.write_bytes(mixed)
        hi = self._open("hindi", self.hindi)
        self.assertEqual([(r["sid"], r["dur"]) for r in hi.SESSIONS], [("old-1", 10), ("hindi-1", 10)])
        self.assertEqual(hi.stats(now_ts=1100)["visits"], 1, "a known browser bridges v1/v2 within the reconnect gap")
        self.assertTrue(self.hindi.read_bytes().startswith(mixed))
        snap = self.root / "backups" / hi.backup["name"]
        self.assertEqual((snap / "play" / self.hindi.name).read_bytes(), mixed)

        hi.reset_for_tests()
        restarted = self._open("hindi", self.hindi)
        self.assertEqual(restarted.stats(now_ts=1100)["total_play"], 20)
        self.assertEqual(restarted.backup["name"], snap.name)
        self.assertEqual(backup_logs.verify(str(snap)), [])

    def test_marathi_writer_recovers_exact_v1_fixture_across_managed_restarts(self):
        path = self.root / "custom-history.jsonl"
        # A stray untagged record before the real v1 boot is not attributable.
        unbound_join = _row("join", 9.0, sid="0009-1", u=BOB, house="ABCDE", char="Unbound")
        seed = unbound_join + MARATHI_V1
        path.write_bytes(seed)
        manifest = backup_logs.take(str(self.root / "managed"), [("play-marathi", [str(path)])],
                                    schema=playlog.SCHEMA_VERSION)
        self.assertEqual(backup_logs.verify(manifest["path"]), [])
        mr = self._open("marathi", path, prepared_backup=manifest, env_var="MARATHI_SESSION_LOG")
        self.assertEqual([(r["sid"], r["dur"], r["char"]) for r in mr.SESSIONS], [("2710-1", 3.0, "Raqesh")])
        session = _when(1001, mr.start, ALICE, "ABCDE", False, "Tanvi", 1)
        _when(1002, mr.switch, session, "Raqesh")
        _when(1003, mr.tick)
        _when(1004, mr.end, session)
        self.assertTrue(session["sid"].startswith("marathi-"))
        contents = path.read_bytes()
        self.assertTrue(contents.startswith(seed))
        events = [json.loads(line) for line in contents[len(seed):].splitlines()]
        self.assertEqual({e["e"] for e in events}, set(playlog.SCHEMA))
        self.assertTrue(all(tuple(e) == playlog.SCHEMA[e["e"]] for e in events))
        self.assertTrue(all((e["game_id"], e["game_name"]) == ("marathi", "Bigg Toss Marathi") for e in events))
        mr.reset_for_tests()
        restarted = self._open("marathi", path, prepared_backup=manifest, env_var="MARATHI_SESSION_LOG")
        s = restarted.stats(now_ts=1100)
        self.assertEqual((s["players"], s["visits"], s["total_play"]), (1, 1, 6))
        self.assertEqual(s["backup"]["name"], manifest["name"])
        self.assertEqual((self.root / "managed" / manifest["name"] / "play-marathi" / path.name).read_bytes(), seed)

    def test_unbound_v1_is_not_inferred_from_its_character_or_version(self):
        path = self.root / "unspecified.jsonl"
        path.write_bytes(MARATHI_V1)
        mr = self._open("marathi", path)
        self.assertFalse(mr.stats()["tracking"])
        self.assertIn("without a trusted edition binding", mr.stats()["problem"])
        self.assertEqual(mr.stats()["visits"], 0)
        self.assertEqual(path.read_bytes(), MARATHI_V1)

    def test_foreign_game_tags_prevent_appending_and_make_untagged_prefix_ambiguous(self):
        mixed = MARATHI_V1 + b"".join([
            _row("boot", 22, "marathi", v=2),
            _row("join", 23, "marathi", sid="marathi-1", u=ALICE, house="ABCDE", char="New"),
            _row("leave", 25, "marathi", sid="marathi-1", dur=2),
            _row("boot", 26, "hindi", label="Bigg Toss Marathi", v=2),
            _row("join", 27, "hindi", sid="hindi-1", u=BOB, house="ABCDE", char="Hindi"),
            _row("leave", 30, "hindi", sid="hindi-1", dur=3),
        ])
        self.marathi.write_bytes(mixed)
        mr = self._open("marathi", self.marathi)
        s = mr.stats(now_ts=50)
        self.assertFalse(s["tracking"])
        self.assertIn("another edition", s["problem"])
        self.assertEqual((s["visits"], s["total_play"], s["top_char"]), (1, 2, "New"))
        self.assertEqual(self.marathi.read_bytes(), mixed)

    def test_adopted_rotated_source_blocks_append_even_with_prepared_backup(self):
        self.marathi.write_bytes(MARATHI_V1)
        archive = self.root / "marathi_sessions-2026-11-25.jsonl.gz"
        archive.write_bytes(b"archived play bytes")
        manifest = backup_logs.take(str(self.root / "managed"), [("play-marathi", [str(self.marathi), str(archive)])])
        self.assertEqual(backup_logs.verify(manifest["path"]), [])
        with self.assertRaisesRegex(playlog.UnreconciledPlayHistory, "unreconciled rotated play history"):
            playlog.validate_log_source(self.marathi)
        mr = playlog.PlayLog("MARATHI_SESSION_LOG", self.marathi.name)
        self.addCleanup(mr.reset_for_tests)
        with mock.patch.dict(os.environ, {"MARATHI_SESSION_LOG": str(self.marathi)}):
            with self.assertRaises(playlog.UnreconciledPlayHistory):
                mr.open_log(prepared_backup=manifest, strict=True)
        self.assertFalse(mr.stats()["tracking"])
        self.assertIn(archive.name, mr.stats()["problem"])
        self.assertEqual(self.marathi.read_bytes(), MARATHI_V1)
        self.assertEqual(archive.read_bytes(), b"archived play bytes")

    def test_aliases_are_rejected_without_writing_a_boot_to_either_path(self):
        self.hindi.write_bytes(self.legacy)
        os.link(self.hindi, self.marathi)
        for game, path in [("hindi", self.hindi), ("marathi", self.marathi)]:
            log = self._open(game, path)
            self.assertFalse(log.stats()["tracking"])
            self.assertIn("non-aliased", log.stats()["problem"])
        self.assertEqual(self.hindi.read_bytes(), self.legacy)
        self.marathi.unlink()
        self.marathi.symlink_to(self.hindi)
        alias = self._open("marathi", self.marathi)
        self.assertFalse(alias.stats()["tracking"])
        self.assertEqual(self.hindi.read_bytes(), self.legacy)

    def test_access_log_aliases_and_archive_names_are_rejected_before_backup(self):
        access = self.root / "access.log"
        traffic = b'{"ts":10,"request":{"uri":"/"}}\n'
        access.write_bytes(traffic)
        rolled = access.with_name("access-2026-11-25T01-02-03.000.log.gz")
        rolled.write_bytes(b"archived traffic bytes")
        symlink = self.root / "play-alias.jsonl"
        symlink.symlink_to(access)
        hardlink = self.root / "play-hardlink.jsonl"
        os.link(rolled, hardlink)
        # A nominal Caddy archive can itself be a symlink to the candidate.
        reverse = self.root / "reverse-aliased.jsonl"
        reverse_archive = access.with_name("access.log.1")
        reverse_archive.symlink_to(reverse)
        unused_archive = access.with_name("access.log.2.gz")
        for path in (access, rolled, symlink, hardlink, reverse, unused_archive):
            with self.subTest(path=path):
                log = playlog.PlayLog("TEST_PLAY_LOG", self.marathi.name, game_id="marathi")
                self.addCleanup(log.reset_for_tests)
                with mock.patch.dict(os.environ, {"TEST_PLAY_LOG": str(path)}):
                    log.open_log(access_log=access)
                self.assertFalse(log.stats()["tracking"])
                self.assertIn("access", log.stats()["problem"])
        self.assertEqual(access.read_bytes(), traffic)
        self.assertEqual(rolled.read_bytes(), b"archived traffic bytes")
        self.assertFalse(reverse.exists())
        self.assertFalse(unused_archive.exists())
        self.assertFalse((self.root / "backups").exists())

    def test_created_access_alias_is_rechecked_after_schema_backup(self):
        access = self.root / "access.log"
        self.hindi.write_bytes(self.legacy)
        take = backup_logs.ensure_for_schema

        def finish_backup(*args, **kwargs):
            backup = take(*args, **kwargs)
            access.symlink_to(self.hindi)
            return backup

        log = playlog.PlayLog("TEST_PLAY_LOG", self.hindi.name)
        self.addCleanup(log.reset_for_tests)
        with mock.patch.dict(os.environ, {"TEST_PLAY_LOG": str(self.hindi)}):
            with mock.patch("playlog.backup_logs.ensure_for_schema", side_effect=finish_backup):
                log.open_log(access_log=access)
        self.assertFalse(log.stats()["tracking"])
        self.assertIn("access", log.stats()["problem"])
        self.assertEqual(self.hindi.read_bytes(), self.legacy)

    def test_exclusive_inode_lock_catches_an_alias_through_a_parent_directory(self):
        folder = self.root / "real"
        folder.mkdir()
        name = "custom.jsonl"
        directory_alias = self.root / "alias"
        directory_alias.symlink_to(folder, target_is_directory=True)
        hi = self._open("hindi", folder / name)
        self.assertTrue(hi.stats()["tracking"])
        before = (folder / name).read_bytes()
        mr = self._open("marathi", directory_alias / name)
        self.assertFalse(mr.stats()["tracking"])
        self.assertIn("already open", mr.stats()["problem"])
        self.assertEqual((folder / name).read_bytes(), before)
        hi.reset_for_tests()
        restarted = self._open("marathi", directory_alias / name)
        self.assertFalse(restarted.stats()["tracking"])
        self.assertIn("another edition", restarted.stats()["problem"])
        self.assertEqual((folder / name).read_bytes(), before)

    def test_unterminated_complete_record_is_recovered_without_appending(self):
        events = _row("boot", 10, "marathi", v=2) + _row(
            "join", 11, "marathi", sid="marathi-1", u=ALICE, house="ABCDE", char="Tanvi"
        ) + _row("leave", 21, "marathi", sid="marathi-1", dur=10)[:-1]
        self.marathi.write_bytes(events)
        manifest = backup_logs.take(str(self.root / "managed"), [("play-marathi", [str(self.marathi)])])
        mr = self._open("marathi", self.marathi, prepared_backup=manifest)
        s = mr.stats(now_ts=1100)
        self.assertEqual((s["visits"], s["total_play"]), (1, 10))
        self.assertFalse(s["tracking"])
        self.assertIn("incomplete final line", s["problem"])
        self.assertEqual(self.marathi.read_bytes(), events)

    def test_validate_snapshot_uses_only_the_verified_copy_not_the_live_writer(self):
        self.marathi.write_bytes(MARATHI_V1)
        live = self._open("marathi", self.marathi)
        session = _when(1002, live.start, BOB, "BBBBB", True, "Tanvi", 1)
        before = self.marathi.read_bytes()
        manifest = backup_logs.take(str(self.root / "managed"), [("play-marathi", [str(self.marathi)])])
        self.assertEqual(backup_logs.verify(manifest["path"]), [])
        copy = Path(manifest["path"]) / manifest["files"][0]["file"]
        os_open = os.open

        def open_only_copy(p, *args, **kwargs):
            self.assertEqual(Path(p), copy)
            return os_open(p, *args, **kwargs)

        with mock.patch("playlog.os.open", side_effect=open_only_copy) as opener:
            playlog.validate_snapshot_play_log(copy, "marathi")
        opener.assert_called_once()
        self.assertEqual(copy.read_bytes(), before)
        self.assertEqual(self.marathi.read_bytes(), before)
        _when(1003, live.end, session)
        self.assertGreater(self.marathi.stat().st_size, len(before))
        self.assertEqual(copy.read_bytes(), before)

    def test_snapshot_validates_binding_not_the_copy_filename(self):
        copy = self.root / "alternate-name.jsonl"
        for edition, seed in [("marathi", MARATHI_V1), ("hindi", self.legacy)]:
            with self.subTest(edition=edition):
                copy.write_bytes(seed)
                playlog.validate_snapshot_play_log(copy, edition)
                self.assertEqual(copy.read_bytes(), seed)
        copy.write_bytes(b"")
        playlog.validate_snapshot_play_log(copy, "hindi")

    def test_snapshot_rejects_bad_partial_foreign_and_unbound_rows(self):
        copy = self.root / "snapshot.jsonl"
        v2_boot = _row("boot", 40, "marathi", v=2)
        for seed, message in [
            (MARATHI_V1[:-1], "incomplete final line"),
            (MARATHI_V1 + b"\xff\n", "invalid JSON event"),
            (MARATHI_V1 + _row("tick", 20, "hindi"), "another edition"),
            (MARATHI_V1 + b'{"e":"tick","ts":20,"game_id":"marathi"}\n', "mismatched game identity"),
            (MARATHI_V1 + b'{"e":"tick","ts":20,"game_id":"unknown","game_name":"Bigg Toss Marathi"}\n',
             "mismatched game identity"),
            (v2_boot + _row("tick", 41), "outside a v1 boot"),
            (MARATHI_V1 + _row("char", 20, sid="never-joined", char="Tanvi"), "no matching session"),
        ]:
            with self.subTest(message=message):
                copy.write_bytes(seed)
                with self.assertRaisesRegex(ValueError, message):
                    playlog.validate_snapshot_play_log(copy, "marathi")
                self.assertEqual(copy.read_bytes(), seed)
        with self.assertRaises(FileNotFoundError):
            playlog.validate_snapshot_play_log(self.root / "missing.jsonl", "marathi")

    def test_old_display_name_replays_under_the_same_stable_game_id(self):
        seed = MARATHI_V1 + b"".join([
            _row("boot", 20, "marathi", label="Marathi House", v=2),
            _row("join", 21, "marathi", label="Marathi House", sid="marathi-old",
                 u=ALICE, house="ABCDE", pub=1, char="Tanvi", n=1),
            _row("leave", 25, "marathi", sid="marathi-old", dur=4, trp=0, slaps=0, n=0),
        ])
        self.marathi.write_bytes(seed)
        playlog.validate_snapshot_play_log(self.marathi, "marathi")
        playlog.validate_live_play_log(self.marathi, "marathi")
        self.assertEqual(self.marathi.read_bytes(), seed)
        log = self._open("marathi", self.marathi)
        self.assertTrue(log.stats(now_ts=1100)["tracking"])
        self.assertEqual(log.stats(now_ts=1100)["total_play"], 7)
        contents = self.marathi.read_bytes()
        self.assertTrue(contents.startswith(seed), "past display names must remain byte-identical")
        self.assertEqual(json.loads(contents[len(seed):])["game_name"], "Bigg Toss Marathi")

    def test_live_validation_never_flocks_an_active_writer(self):
        self.marathi.write_bytes(MARATHI_V1)
        log = self._open("marathi", self.marathi)
        self.assertTrue(log.stats()["tracking"])
        before = self.marathi.read_bytes()
        os_open = os.open

        def open_readonly(path, flags, *args):
            self.assertEqual(Path(path), self.marathi)
            self.assertEqual(flags & os.O_ACCMODE, os.O_RDONLY)
            self.assertFalse(flags & (os.O_CREAT | os.O_APPEND | os.O_TRUNC))
            return os_open(path, flags, *args)

        with mock.patch("playlog.os.open", side_effect=open_readonly) as opener:
            with mock.patch("playlog.fcntl.flock", side_effect=AssertionError("live reader must not lock")):
                playlog.validate_live_play_log(self.marathi, "marathi")
        opener.assert_called_once()
        self.assertEqual(self.marathi.read_bytes(), before)

    def test_live_validation_detects_partial_tail_after_a_good_snapshot(self):
        self.marathi.write_bytes(MARATHI_V1)
        manifest = backup_logs.take(str(self.root / "managed"), [("play-marathi", [str(self.marathi)])])
        copy = Path(manifest["path"]) / manifest["files"][0]["file"]
        playlog.validate_snapshot_play_log(copy, "marathi")
        seed = MARATHI_V1 + b'{"e":"tick"'
        self.marathi.write_bytes(seed)
        with self.assertRaisesRegex(ValueError, "incomplete final line"):
            playlog.validate_live_play_log(self.marathi, "marathi")
        self.assertEqual(self.marathi.read_bytes(), seed)
        self.assertEqual(copy.read_bytes(), MARATHI_V1)

    def test_live_validation_checks_appended_bytes_in_a_separate_pinned_range(self):
        pinned = playlog._pinned_lines
        for game in ("marathi", "hindi"):
            with self.subTest(game=game):
                self.marathi.write_bytes(MARATHI_V1)
                appended = _row("tick", 20, game, label="Bigg Toss Marathi")
                limits = []

                def append_after_first_range(fh, size):
                    limits.append(size)
                    yield from pinned(fh, size)
                    if len(limits) == 1:
                        with self.marathi.open("ab") as writer:
                            writer.write(appended)

                with mock.patch("playlog._pinned_lines", side_effect=append_after_first_range):
                    if game == "hindi":
                        with self.assertRaisesRegex(ValueError, "another edition"):
                            playlog.validate_live_play_log(self.marathi, "marathi")
                    else:
                        playlog.validate_live_play_log(self.marathi, "marathi")
                self.assertEqual(limits, [len(MARATHI_V1), len(appended)])
                self.assertEqual(self.marathi.read_bytes(), MARATHI_V1 + appended)

    def test_live_validation_rejects_replaced_source(self):
        self.marathi.write_bytes(MARATHI_V1)
        replacement = self.root / "replacement"
        replacement.write_bytes(MARATHI_V1)
        pinned = playlog._pinned_lines

        def replace_after_read(fh, size):
            yield from pinned(fh, size)
            replacement.replace(self.marathi)

        with mock.patch("playlog._pinned_lines", side_effect=replace_after_read):
            with self.assertRaisesRegex(OSError, "replaced during validation"):
                playlog.validate_live_play_log(self.marathi, "marathi")

    def test_live_validation_allows_initial_absence_but_rejects_aliased_files(self):
        playlog.validate_live_play_log(self.marathi, "marathi")
        self.assertFalse(self.marathi.exists())
        self.hindi.write_bytes(self.legacy)
        os.link(self.hindi, self.marathi)
        with self.assertRaisesRegex(OSError, "non-aliased"):
            playlog.validate_live_play_log(self.marathi, "marathi")
        self.marathi.unlink()
        self.marathi.symlink_to(self.hindi)
        with self.assertRaises(OSError):
            playlog.validate_live_play_log(self.marathi, "marathi")
        self.assertEqual(self.hindi.read_bytes(), self.legacy)

    def test_short_write_disables_tracking_and_restart_does_not_append_over_tail(self):
        self.hindi.write_bytes(self.legacy)
        log = self._open("hindi", self.hindi)
        before = self.hindi.read_bytes()
        fh = log._fh

        class ShortWriter:
            def write(self, data):
                return fh.write(data[:12])

            def close(self):
                fh.close()

        log._fh = ShortWriter()
        live = _when(1100, log.start, BOB, "BBBBB", True, "X", 1)
        self.assertFalse(log.stats(now_ts=1101)["tracking"])
        self.assertIn("short write", log.stats(now_ts=1101)["problem"])
        damaged = self.hindi.read_bytes()
        self.assertTrue(damaged.startswith(before))
        _when(1101, log.switch, live, "Y")
        _when(1102, log.tick)
        _when(1103, log.end, live)
        self.assertEqual(self.hindi.read_bytes(), damaged)
        restarted = self._open("hindi", self.hindi)
        s = restarted.stats(now_ts=1200)
        self.assertFalse(s["tracking"])
        self.assertIn("incomplete final line", s["problem"])
        self.assertEqual((s["visits"], s["total_play"]), (1, 10))
        self.assertEqual(self.hindi.read_bytes(), damaged)

    def test_write_error_leaves_complete_history_readable_and_restartable(self):
        self.hindi.write_bytes(self.legacy)
        log = self._open("hindi", self.hindi)
        before = self.hindi.read_bytes()
        fh = log._fh
        log._fh = mock.Mock()
        log._fh.write.side_effect = OSError("disk full")
        log._fh.close.side_effect = fh.close
        _when(1100, log.start, BOB, "BBBBB", True, "X", 1)
        s = log.stats(now_ts=1101)
        self.assertFalse(s["tracking"])
        self.assertIn("disk full", s["problem"])
        self.assertEqual(self.hindi.read_bytes(), before)
        restarted = self._open("hindi", self.hindi)
        self.assertTrue(restarted.stats(now_ts=1200)["tracking"])
        self.assertEqual(restarted.stats(now_ts=1200)["total_play"], 10)
        self.assertTrue(self.hindi.read_bytes().startswith(before))


if __name__ == "__main__":
    unittest.main()
