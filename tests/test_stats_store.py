"""Comprehensive tests for stats_store.py (SQLite incremental access-log store)."""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import backup_logs
import stats_store


def _make_event(ts, uri="/", ip="203.0.113.1", status=200, use_remote_ip=False):
    req = {"uri": uri, "method": "GET", "host": "biggtoss.com"}
    if ip is not None:
        if use_remote_ip:
            req["remote_ip"] = ip
        else:
            req["client_ip"] = ip
    return {"ts": ts, "status": status, "request": req}


def _append_events(path, events):
    with open(path, "ab") as fh:
        for ev in events:
            fh.write((json.dumps(ev) + "\n").encode("utf-8"))


def _write_gz_events(path, events):
    raw = "".join(json.dumps(ev) + "\n" for ev in events).encode("utf-8")
    with gzip.open(path, "wb") as fh:
        fh.write(raw)


def _fingerprint(path):
    p = Path(path)
    data = p.read_bytes()
    return {
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "mtime_ns": p.stat().st_mtime_ns,
    }


def _reference_collect(access_log, window="all", now_ts=None):
    """Reference naive full-scan parser matching server.py collect_stats() semantics."""
    now_val = time.time() if now_ts is None else float(now_ts)
    since = stats_store.parse_window(window, now_ts=now_val)
    skip = {"/stats", "/api/stats", "/healthz", "/favicon.ico"}

    pages = 0
    games = 0
    other = 0
    page_ips = set()
    game_ips = set()
    all_ips = set()
    by_hour = {}
    by_hour_active = {}
    by_day = {}
    first_ts = last_ts = None
    events = 0
    paths = backup_logs.log_files(access_log)

    for p in paths:
        opener = (
            lambda fp=p: gzip.open(fp, "rt", encoding="utf-8", errors="replace")
            if fp.endswith(".gz")
            else open(fp, "rt", encoding="utf-8", errors="replace")
        )
        try:
            fh = opener()
        except OSError:
            continue
        with fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                ts = e.get("ts")
                if not isinstance(ts, (int, float)) or isinstance(ts, bool):
                    continue
                if since is not None and ts < since:
                    continue
                req = e.get("request") or {}
                uri = (req.get("uri") or "/").split("?")[0]
                if uri in skip or uri.startswith("/apple-touch"):
                    continue
                status = int(e.get("status") or 0)
                ip = (req.get("client_ip") or req.get("remote_ip") or "").split("%")[0]
                if ip.startswith("::ffff:"):
                    ip = ip[7:]
                events += 1
                first_ts = ts if first_ts is None else min(first_ts, ts)
                last_ts = ts if last_ts is None else max(last_ts, ts)
                hour = time.strftime("%Y-%m-%d %H:00", time.gmtime(ts))
                day = time.strftime("%Y-%m-%d", time.gmtime(ts))
                if ip:
                    all_ips.add(ip)
                    by_hour.setdefault(hour, set()).add(ip)
                    by_day.setdefault(day, set()).add(ip)
                is_page = uri in ("/", "") and status < 400
                is_game = uri.startswith("/ws") and status in (101, 200)
                if is_page:
                    pages += 1
                    if ip:
                        page_ips.add(ip)
                        by_hour_active.setdefault(hour, set()).add(ip)
                elif is_game:
                    games += 1
                    if ip:
                        game_ips.add(ip)
                        by_hour_active.setdefault(hour, set()).add(ip)
                else:
                    other += 1

    def _fill(bucket_map, start_ts, end_ts, step, fmt):
        if start_ts is None or end_ts is None:
            return []
        t0 = int(start_ts) - (int(start_ts) % step)
        t1 = int(end_ts) - (int(end_ts) % step)
        if since is not None:
            t0 = max(t0, int(since) - (int(since) % step))
        out = []
        t = t0
        cap = 24 * 120 if step == 3600 else 4000
        while t <= t1:
            label = time.strftime(fmt, time.gmtime(t))
            n = len(bucket_map.get(label, ()))
            out.append({"t": label, "users": n, "distinct": n})
            t += step
            if len(out) > 24 * 5000:
                break
        if len(out) > cap:
            out = out[-cap:]
        return out

    end_bound = now_val
    if last_ts is not None and last_ts > end_bound:
        end_bound = last_ts
    start_bound = first_ts if first_ts is not None else end_bound
    if since is not None:
        start_bound = since

    return {
        "window": window or "all",
        "events": events,
        "from": int(first_ts) if first_ts else None,
        "to": int(last_ts) if last_ts else None,
        "generated_at": int(now_val),
        "pages": pages,
        "distinct_visitors": len(page_ips),
        "game_sessions": games,
        "distinct_players": len(game_ips),
        "distinct_ips": len(all_ips),
        "other_requests": other,
        "hourly_active": _fill(by_hour_active, start_bound, end_bound, 3600, "%Y-%m-%d %H:00"),
        "by_hour": _fill(by_hour, start_bound, end_bound, 3600, "%Y-%m-%d %H:00"),
        "by_day": _fill(by_day, start_bound, end_bound, 86400, "%Y-%m-%d"),
        "log_files": len(paths),
    }


class StatsStoreTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.log_dir = self.root / "logs"
        self.log_dir.mkdir()
        self.db_dir = self.root / "db"
        self.db_dir.mkdir()
        self.live_log = self.log_dir / "access.log"
        self.db_path = self.db_dir / "stats.db"
        self._stores = []
        self.addCleanup(self._close_stores)

    def _close_stores(self):
        for s in self._stores:
            s.close()

    def _open_store(self, db_path=None):
        s = stats_store.StatsStore(
            str(self.live_log),
            db_path=str(self.db_path) if db_path is None else db_path,
        )
        self._stores.append(s)
        return s

    def test_discovers_logrotate_and_caddy_rolled_and_matches_reference(self):
        """Both logrotate-style and Caddy-rolled archives match naive full scan across all windows."""
        # Fixed reference time: 2026-12-08 12:30:00 UTC
        now_ts = 1796733000.0

        # 1) Old logrotate .gz archive (15 days ago)
        lr_gz = self.log_dir / "access.log-2026-11-29.gz"
        _write_gz_events(lr_gz, [
            _make_event(now_ts - 15 * 86400, "/", "198.51.100.1", 200),
            _make_event(now_ts - 15 * 86400 + 60, "/ws?room=ABCD", "198.51.100.1", 101),
            _make_event(now_ts - 15 * 86400 + 120, "/stats", "198.51.100.99", 200),  # skipped
        ])

        # 2) Uncompressed logrotate archive (5 days ago)
        lr_plain = self.log_dir / "access.log-2026-11-30"
        _append_events(lr_plain, [
            _make_event(now_ts - 5 * 86400, "/?utm=1", "::ffff:198.51.100.2", 200),
            _make_event(now_ts - 5 * 86400 + 30, "/app.js", "198.51.100.2", 200),
            _make_event(now_ts - 5 * 86400 + 40, "/apple-touch-icon.png", "198.51.100.3", 200),  # skipped
        ])

        # 3) Caddy-rolled .gz archive (2 days ago)
        caddy_gz = self.log_dir / "access-2026-12-07T14-50-31.850-size.log.gz"
        _write_gz_events(caddy_gz, [
            _make_event(now_ts - 2 * 86400, "/", "fe80::1%eth0", 200, use_remote_ip=True),
            _make_event(now_ts - 2 * 86400 + 10, "/ws", "fe80::1", 200),  # same normalized IP
            _make_event(now_ts - 2 * 86400 + 20, "/", "198.51.100.4", 404),  # status >= 400 -> other
            _make_event(now_ts - 2 * 86400 + 30, "/ws", "198.51.100.4", 400),  # ws 400 -> other
            _make_event(now_ts - 2 * 86400 + 40, "/api/stats?w=7d", "198.51.100.4", 200),  # skipped
        ])

        # 4) Live access.log (recent 12h)
        _append_events(self.live_log, [
            _make_event(now_ts - 3600 * 6, "/", "198.51.100.5", 200),
            _make_event(now_ts - 3600 * 5, "?q=1", "198.51.100.6", 200),  # uri "" -> page
            _make_event(now_ts - 3600 * 4, "/ws", "198.51.100.5", 101),
            _make_event(now_ts - 3600 * 3, "/", "", 200),  # empty IP: counted in pages/events, not distinct
            _make_event(now_ts - 3600 * 2, "/healthz", "198.51.100.7", 200),  # skipped
            _make_event(now_ts - 3600 * 1, "/favicon.ico", "198.51.100.8", 200),  # skipped
            _make_event(now_ts - 60, "/style.css", "198.51.100.9", 200),
        ])

        store = self._open_store()
        for win in ("all", "30d", "7d", "24h", "bogus", ""):
            got = store.collect(window=win, now_ts=now_ts)
            ref = _reference_collect(str(self.live_log), window=win, now_ts=now_ts)
            for key in ref:
                self.assertEqual(got[key], ref[key], "mismatch on window=%r key=%s" % (win, key))
            self.assertEqual(got["log_files"], 4)
            self.assertEqual(got["health"]["status"], "ok")
            self.assertEqual(got["health"]["db_mode"], "sqlite")
            self.assertEqual(got["stats_engine"], "sqlite")

    def test_incremental_live_append_and_noop_skip(self):
        """Appending lines to live file reads only new bytes; idle refresh skips files."""
        now_ts = 1796733000.0
        _append_events(self.live_log, [
            _make_event(now_ts - 120, "/", "203.0.113.10", 200),
        ])
        store = self._open_store()
        r1 = store.refresh()
        self.assertEqual(r1["files_read"], 1)
        self.assertEqual(r1["events_added"], 1)

        # No changes -> nothing re-read
        r2 = store.refresh()
        self.assertEqual(r2["files_read"], 0)
        self.assertEqual(r2["files_skipped"], 1)

        # Append two more events
        _append_events(self.live_log, [
            _make_event(now_ts - 60, "/ws", "203.0.113.10", 101),
            _make_event(now_ts - 30, "/", "203.0.113.11", 200),
        ])
        r3 = store.refresh()
        self.assertEqual(r3["files_read"], 1)
        self.assertEqual(r3["events_added"], 2)

        payload = store.collect("all", now_ts=now_ts)
        self.assertEqual(payload["events"], 3)
        self.assertEqual(payload["pages"], 2)
        self.assertEqual(payload["game_sessions"], 1)
        self.assertEqual(payload["distinct_visitors"], 2)
        self.assertEqual(payload["distinct_players"], 1)

    def test_partial_line_at_eof_waits_for_newline(self):
        """Mid-write partial line at EOF must not be dropped or counted as bad."""
        now_ts = 1796733000.0
        _append_events(self.live_log, [
            _make_event(now_ts - 100, "/", "203.0.113.20", 200),
        ])
        full_line = (json.dumps(_make_event(now_ts - 50, "/ws", "203.0.113.21", 101)) + "\n").encode("utf-8")
        half1 = full_line[:25]
        half2 = full_line[25:]

        with open(self.live_log, "ab") as fh:
            fh.write(half1)

        store = self._open_store()
        p1 = store.collect("all", now_ts=now_ts)
        self.assertEqual(p1["events"], 1)
        self.assertEqual(p1["game_sessions"], 0)
        self.assertEqual(p1["health"]["bad_lines"], 0)
        self.assertEqual(p1["health"]["status"], "ok")

        # Complete the line with trailing newline
        with open(self.live_log, "ab") as fh:
            fh.write(half2)

        p2 = store.collect("all", now_ts=now_ts)
        self.assertEqual(p2["events"], 2)
        self.assertEqual(p2["game_sessions"], 1)
        self.assertEqual(p2["distinct_players"], 1)
        self.assertEqual(p2["health"]["bad_lines"], 0)

    def test_caddy_rotation_zero_double_counting_zero_loss(self):
        """Rotating live log into Caddy-rolled .gz + new live file produces exact counts."""
        now_ts = 1796733000.0
        initial_events = [
            _make_event(now_ts - 300, "/", "203.0.113.30", 200),
            _make_event(now_ts - 240, "/ws", "203.0.113.30", 101),
        ]
        _append_events(self.live_log, initial_events)

        store = self._open_store()
        p1 = store.collect("all", now_ts=now_ts)
        self.assertEqual(p1["events"], 2)

        # Simulate Caddy rotation:
        # 1) Old live file receives one final line and gets compressed to Caddy-rolled .gz
        rolled_events = initial_events + [
            _make_event(now_ts - 180, "/", "203.0.113.31", 200),
        ]
        rolled_gz = self.log_dir / "access-2026-12-07T14-50-31.850-size.log.gz"
        _write_gz_events(rolled_gz, rolled_events)

        # 2) Move old live file out of the way (simulating Caddy's rename) and create a brand-new inode
        staging = self.root / "moved_old_live"
        os.rename(self.live_log, staging)

        # Check intermediate instant where rolled .gz exists and new live file isn't created yet
        p_mid = store.collect("all", now_ts=now_ts)
        self.assertEqual(p_mid["events"], 3)
        self.assertEqual(p_mid["pages"], 2)
        self.assertEqual(p_mid["game_sessions"], 1)

        # 3) Caddy opens new live file (new inode) and writes new events
        new_live_events = [
            _make_event(now_ts - 60, "/", "203.0.113.32", 200),
            _make_event(now_ts - 30, "/ws", "203.0.113.32", 101),
        ]
        _append_events(self.live_log, new_live_events)

        p2 = store.collect("all", now_ts=now_ts)
        self.assertEqual(p2["events"], 5)
        self.assertEqual(p2["pages"], 3)
        self.assertEqual(p2["game_sessions"], 2)
        self.assertEqual(p2["distinct_ips"], 3)
        self.assertEqual(p2["log_files"], 2)

        # Verify exact match against reference full scan
        ref = _reference_collect(str(self.live_log), window="all", now_ts=now_ts)
        for key in ("events", "pages", "game_sessions", "distinct_visitors", "distinct_players", "distinct_ips"):
            self.assertEqual(p2[key], ref[key])

    def test_gz_archive_parsed_only_once(self):
        """Completed .gz archive is never re-opened or re-decompressed on subsequent refreshes."""
        now_ts = 1796733000.0
        gz_path = self.log_dir / "access-2026-12-07T14-50-31.850-size.log.gz"
        _write_gz_events(gz_path, [
            _make_event(now_ts - 86400, "/", "203.0.113.40", 200),
        ])

        store = self._open_store()
        real_gzip_file = gzip.GzipFile
        with mock.patch("stats_store.gzip.GzipFile", wraps=real_gzip_file) as spy:
            r1 = store.refresh()
            self.assertEqual(spy.call_count, 1)
            self.assertEqual(r1["files_read"], 1)
            self.assertEqual(r1["events_added"], 1)

            r2 = store.refresh()
            self.assertEqual(spy.call_count, 1, "completed .gz must not be decompressed again")
            self.assertEqual(r2["files_read"], 0)
            self.assertEqual(r2["files_skipped"], 1)

        # Reopening a fresh StatsStore against the same SQLite DB also skips the completed .gz
        store.close()
        store2 = self._open_store()
        with mock.patch("stats_store.gzip.GzipFile", wraps=real_gzip_file) as spy2:
            r3 = store2.refresh()
            self.assertEqual(spy2.call_count, 0)
            self.assertEqual(r3["files_skipped"], 1)
        p = store2.collect("all", now_ts=now_ts)
        self.assertEqual(p["events"], 1)

    def test_corrupt_truncated_gz_rolls_back_and_recovers_when_complete(self):
        """Truncated or corrupt .gz surfaces in health['corrupt_files'] and recovers once complete."""
        now_ts = 1796733000.0
        _append_events(self.live_log, [
            _make_event(now_ts - 60, "/", "203.0.113.50", 200),
        ])

        # Build a valid gzip payload and write only a truncated prefix
        good_events = [
            _make_event(now_ts - 86400, "/", "203.0.113.51", 200),
            _make_event(now_ts - 86300, "/ws", "203.0.113.51", 101),
        ]
        good_gz_bytes = gzip.compress(
            "".join(json.dumps(e) + "\n" for e in good_events).encode("utf-8")
        )
        gz_path = self.log_dir / "access-2026-12-07T10-00-00.000.log.gz"
        gz_path.write_bytes(good_gz_bytes[: max(15, len(good_gz_bytes) // 2)])

        # Also test a 0-byte .gz archive
        zero_gz = self.log_dir / "access-2026-12-07T11-00-00.000.log.gz"
        zero_gz.write_bytes(b"")

        store = self._open_store()
        p1 = store.collect("all", now_ts=now_ts)
        self.assertEqual(p1["events"], 1)  # live event still counted, partial gz rolled back
        self.assertEqual(p1["health"]["status"], "warn")
        self.assertIn(gz_path.name, p1["health"]["corrupt_files"])
        self.assertIn(zero_gz.name, p1["health"]["corrupt_files"])
        self.assertTrue(any("Corrupt" in w for w in p1["health"]["warnings"]))

        # Replace both with complete valid gzip archives
        gz_path.write_bytes(good_gz_bytes)
        _write_gz_events(zero_gz, [_make_event(now_ts - 43200, "/", "203.0.113.52", 200)])

        p2 = store.collect("all", now_ts=now_ts)
        self.assertEqual(p2["events"], 4)
        self.assertEqual(p2["health"]["corrupt_files"], [])
        self.assertEqual(p2["health"]["status"], "ok")

    def test_unreadable_file_surfaces_in_health(self):
        """Unreadable matched log file doesn't crash and reports in health['unreadable_files']."""
        if os.geteuid() == 0:
            self.skipTest("chmod 000 does not block reads when running as root")

        now_ts = 1796733000.0
        _append_events(self.live_log, [
            _make_event(now_ts - 60, "/", "203.0.113.60", 200),
        ])
        locked = self.log_dir / "access.log-2026-12-01"
        _append_events(locked, [
            _make_event(now_ts - 86400, "/", "203.0.113.61", 200),
        ])
        os.chmod(locked, 0o000)
        self.addCleanup(lambda: os.chmod(locked, 0o644) if locked.exists() else None)

        store = self._open_store()
        p = store.collect("all", now_ts=now_ts)
        self.assertEqual(p["events"], 1)
        self.assertEqual(p["health"]["status"], "warn")
        self.assertIn(locked.name, p["health"]["unreadable_files"])
        self.assertTrue(any("Unreadable" in w for w in p["health"]["warnings"]))

    def test_unmatched_non_empty_file_surfaces_in_health(self):
        """Non-empty unmatched file in log dir is flagged; dotfiles, empty files, and own DB are ignored."""
        now_ts = 1796733000.0
        _append_events(self.live_log, [
            _make_event(now_ts - 60, "/", "203.0.113.70", 200),
        ])
        # Put SQLite DB inside log_dir to ensure it does not trigger unmatched_files
        colocated_db = self.log_dir / "stats_cache.db"
        # Ignored files: hidden dotfile and 0-byte file
        (self.log_dir / ".hidden-note").write_bytes(b"ignore me")
        (self.log_dir / "empty.log").write_bytes(b"")
        # Should be flagged: non-empty unmatched file
        stray = self.log_dir / "caddy_other.log"
        stray.write_bytes(b"stray log bytes\n")

        store = self._open_store(db_path=str(colocated_db))
        p = store.collect("all", now_ts=now_ts)
        self.assertEqual(p["health"]["unmatched_files"], ["caddy_other.log"])
        self.assertEqual(p["health"]["status"], "warn")
        self.assertTrue(any("Unmatched" in w for w in p["health"]["warnings"]))

    def test_playlog_gap_days_detection(self):
        """Days with playlog visits > 0 and 0 access-log events surface in health['gap_days']."""
        # 2026-12-05 12:00 UTC and 2026-12-07 12:00 UTC have access events; 2026-12-06 has none.
        day5 = 1796472000.0  # 2026-12-05 12:00:00 UTC
        day7 = day5 + 2 * 86400  # 2026-12-07 12:00:00 UTC
        self.assertEqual(time.strftime("%Y-%m-%d", time.gmtime(day5)), "2026-12-05")
        self.assertEqual(time.strftime("%Y-%m-%d", time.gmtime(day7)), "2026-12-07")

        _append_events(self.live_log, [
            _make_event(day5, "/", "203.0.113.80", 200),
            _make_event(day7, "/", "203.0.113.81", 200),
        ])

        play_stats = {
            "daily": [
                {"t": "2026-12-07", "visits": 4, "players": 2},  # has access events -> OK
                {"t": "2026-12-06", "visits": 3, "players": 2},  # missing access events -> GAP
                {"t": "2026-12-05", "visits": 1, "players": 1},  # has access events -> OK
                {"t": "2026-11-20", "visits": 5, "players": 3},  # before 2026-11-27 -> NOT a gap
            ]
        }

        store = self._open_store()
        p = store.collect("all", play_stats=play_stats, now_ts=day7 + 3600)
        self.assertEqual(p["health"]["gap_days"], ["2026-12-06"])
        self.assertEqual(p["health"]["status"], "warn")
        self.assertTrue(any("2026-12-06" in w for w in p["health"]["warnings"]))

    def test_bad_lines_counted_without_crashing(self):
        """Malformed JSON and missing-ts lines increment bad_lines and skip cleanly."""
        now_ts = 1796733000.0
        with open(self.live_log, "ab") as fh:
            fh.write(b"{not valid json\n")
            fh.write(b'{"status": 200, "request": {"uri": "/"}}\n')  # missing ts
            fh.write(b'["a", "list"]\n')
            fh.write((json.dumps(_make_event(now_ts - 10, "/", "203.0.113.90", 200)) + "\n").encode("utf-8"))

        store = self._open_store()
        p = store.collect("all", now_ts=now_ts)
        self.assertEqual(p["events"], 1)
        self.assertEqual(p["health"]["bad_lines"], 3)
        self.assertEqual(p["health"]["status"], "warn")
        self.assertTrue(any("malformed" in w for w in p["health"]["warnings"]))

    def test_privacy_no_raw_ips_in_db_or_output(self):
        """Raw IP addresses must never appear in SQLite bytes or JSON output."""
        now_ts = 1796733000.0
        ips = ["203.0.113.123", "198.51.100.244", "2001:db8:85a3::8a2e:370:7334"]
        _append_events(self.live_log, [
            _make_event(now_ts - 300, "/", ips[0], 200),
            _make_event(now_ts - 200, "/ws", "::ffff:" + ips[1], 101),
            _make_event(now_ts - 100, "/", ips[2] + "%eth0", 200),
        ])

        store = self._open_store()
        payload = store.collect("all", now_ts=now_ts)
        store.close()

        # Check JSON payload
        payload_blob = json.dumps(payload)
        for ip in ips:
            self.assertNotIn(ip, payload_blob)

        # Check all SQLite files (.db, -wal, -shm) as raw bytes
        db_bytes = b""
        for suffix in ("", "-wal", "-shm"):
            fp = Path(str(self.db_path) + suffix)
            if fp.exists():
                db_bytes += fp.read_bytes()
        self.assertGreater(len(db_bytes), 0)
        for ip in ips:
            self.assertNotIn(ip.encode("utf-8"), db_bytes)
            self.assertNotIn(ip.encode("ascii"), db_bytes)

    def test_read_only_guarantee_access_logs_byte_identical(self):
        """Every access log file keeps identical (size, sha256, mtime_ns) before and after collect()."""
        now_ts = 1796733000.0
        rotated = self.log_dir / "access.log-2026-12-01"
        caddy_gz = self.log_dir / "access-2026-12-07T14-50-31.850-size.log.gz"
        _append_events(self.live_log, [_make_event(now_ts - 60, "/", "192.0.2.1", 200)])
        _append_events(rotated, [_make_event(now_ts - 86400, "/ws", "192.0.2.2", 101)])
        _write_gz_events(caddy_gz, [_make_event(now_ts - 172800, "/", "192.0.2.3", 200)])

        targets = (self.live_log, rotated, caddy_gz)
        before = {p.name: _fingerprint(p) for p in targets}

        store = self._open_store()
        store.collect("all", now_ts=now_ts)
        store.collect("24h", now_ts=now_ts)
        store.refresh()

        after = {p.name: _fingerprint(p) for p in targets}
        self.assertEqual(before, after)

    def test_db_recovery_schema_mismatch_corruption_and_memory_fallback(self):
        """Schema mismatch, corrupt DB file, and unwritable DB path all recover without crashing."""
        now_ts = 1796733000.0
        _append_events(self.live_log, [
            _make_event(now_ts - 60, "/", "192.0.2.10", 200),
            _make_event(now_ts - 30, "/ws", "192.0.2.11", 101),
        ])

        # 1) Schema version mismatch -> resets tables inside DB and rebuilds cleanly
        mismatch_db = self.db_dir / "old_schema.db"
        conn = sqlite3.connect(str(mismatch_db))
        conn.execute("CREATE TABLE meta (k TEXT PRIMARY KEY, v TEXT NOT NULL)")
        conn.execute("INSERT INTO meta(k, v) VALUES ('schema_version', '999')")
        conn.commit()
        conn.close()

        s1 = self._open_store(db_path=str(mismatch_db))
        p1 = s1.collect("all", now_ts=now_ts)
        self.assertEqual(p1["events"], 2)
        self.assertEqual(p1["health"]["db_mode"], "sqlite")
        self.assertEqual(p1["health"]["status"], "ok")

        # 2) Corrupt DB file -> quarantined and rebuilt cleanly from access logs
        corrupt_db = self.db_dir / "corrupt.db"
        corrupt_db.write_bytes(b"NOT A VALID SQLITE FILE AT ALL " * 20)
        s2 = self._open_store(db_path=str(corrupt_db))
        p2 = s2.collect("all", now_ts=now_ts)
        self.assertEqual(p2["events"], 2)
        self.assertEqual(p2["health"]["db_mode"], "sqlite")
        self.assertEqual(p2["health"]["status"], "warn")

        # 3) Unwritable DB path (parent is a regular file) -> clean fallback to :memory:
        blocker = self.db_dir / "not_a_dir"
        blocker.write_bytes(b"file")
        bad_db_path = blocker / "stats.db"
        s3 = self._open_store(db_path=str(bad_db_path))
        p3 = s3.collect("all", now_ts=now_ts)
        self.assertEqual(p3["events"], 2)
        self.assertEqual(p3["health"]["db_mode"], "memory")
        self.assertEqual(p3["stats_engine"], "sqlite-memory")
        self.assertEqual(p3["health"]["status"], "warn")

        # 4) Explicit :memory: mode has status ok (no fallback warning)
        s4 = self._open_store(db_path=":memory:")
        p4 = s4.collect("all", now_ts=now_ts)
        self.assertEqual(p4["events"], 2)
        self.assertEqual(p4["health"]["db_mode"], "memory")
        self.assertEqual(p4["health"]["status"], "ok")

    def test_thread_safety_concurrent_collect(self):
        """Concurrent collect() calls across threads succeed without SQLite locking errors."""
        now_ts = 1796733000.0
        _append_events(self.live_log, [
            _make_event(now_ts - i * 10, "/" if i % 2 == 0 else "/ws", "192.0.2.%d" % (i % 50 + 1), 200 if i % 2 == 0 else 101)
            for i in range(40)
        ])
        store = self._open_store()
        errors = []
        results = []

        def worker(win):
            try:
                for _ in range(5):
                    results.append(store.collect(win, now_ts=now_ts))
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(w,)) for w in ("all", "24h", "7d", "30d")]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(errors, [])
        self.assertEqual(len(results), 20)
        for res in results:
            self.assertEqual(res["events"], 40)

    def test_refuses_unsafe_db_path_pointing_at_log_file(self):
        """Misconfiguring STATS_DB to point at a log or playlog file must never alter it."""
        now_ts = 1796733000.0
        _append_events(self.live_log, [_make_event(now_ts - 60, "/", "192.0.2.99", 200)])
        play_file = self.db_dir / "sessions.jsonl"
        play_file.write_text('{"e":"boot","ts":1}\n', encoding="utf-8")

        live_before = _fingerprint(self.live_log)
        play_before = _fingerprint(play_file)

        for bad_target in (str(self.live_log), str(play_file)):
            store = self._open_store(db_path=bad_target)
            payload = store.collect("all", now_ts=now_ts)
            self.assertEqual(payload["events"], 1)
            self.assertEqual(payload["health"]["db_mode"], "memory")
            self.assertEqual(payload["health"]["status"], "warn")
            self.assertTrue(any("unsafe" in w.lower() for w in payload["health"]["warnings"]))

        self.assertEqual(_fingerprint(self.live_log), live_before)
        self.assertEqual(_fingerprint(play_file), play_before)


if __name__ == "__main__":
    unittest.main()
